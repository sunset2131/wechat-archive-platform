from __future__ import annotations

import hashlib
import sqlite3
import uuid

from sqlalchemy import func, select

from wechat_archive.archive.cursors import advance_cursor
from wechat_archive.archive.service import SourceSnapshots, collect_conversation_messages
from wechat_archive.db.models import Account, Conversation, Message, SyncCursor


def _make_db(path, username):
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE Name2Id(user_name TEXT PRIMARY KEY, is_session INTEGER)")
    conn.execute("INSERT INTO Name2Id(rowid, user_name, is_session) VALUES (1, 'self', 0)")
    conn.execute("INSERT INTO Name2Id(rowid, user_name, is_session) VALUES (2, 'other', 0)")
    conn.execute(
        f"""
        CREATE TABLE [{table}] (
            local_id INTEGER PRIMARY KEY,
            server_id INTEGER,
            local_type INTEGER,
            create_time INTEGER,
            real_sender_id INTEGER,
            message_content BLOB,
            WCDB_CT_message_content INTEGER,
            source BLOB,
            WCDB_CT_source INTEGER,
            sort_seq INTEGER,
            server_seq INTEGER
        )
        """
    )
    conn.executemany(
        f"INSERT INTO [{table}] VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, 100, 1, 1700000000, 1, "hello", 0, "<msgsource/>", 0, 1700000000000, 1),
            (2, 101, 1, 1700000001, 2, "world", 0, "<msgsource/>", 0, 1700000001000, 2),
        ],
    )
    conn.commit()
    conn.close()
    return str(path)


def test_collects_incrementally(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"chat-{suffix}"
    db_path = _make_db(tmp_path / "message_0.db", username)
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=username,
        display_name="Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()

    sources = SourceSnapshots(
        message_paths={"message/message_0.db": db_path},
        generation_by_db={"message/message_0.db": "gen-1"},
        session_db=None,
        contact_db=None,
    )
    stats = collect_conversation_messages(
        db,
        account.id,
        conversation,
        sources,
        names={"self": "Me", "other": "Other"},
        display_name_fn=lambda name, names: names.get(name, name),
        self_username="self",
    )
    db.flush()
    assert stats.inserted == 2
    assert stats.seen == 2
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    )
    assert count == 2
    cursor = db.scalar(
        select(SyncCursor).where(SyncCursor.account_id == account.id)
    )
    assert cursor.last_local_id == 2
    assert cursor.source_generation == "gen-1:t0"

    first_checked = cursor.last_create_time
    stats2 = collect_conversation_messages(
        db,
        account.id,
        conversation,
        sources,
        names={"self": "Me", "other": "Other"},
        display_name_fn=lambda name, names: names.get(name, name),
        self_username="self",
    )
    db.flush()
    assert stats2.seen == 0
    assert stats2.inserted == 0
    count2 = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    )
    assert count2 == 2
    db.refresh(cursor)
    assert cursor.last_create_time == first_checked


def test_max_messages_limits_one_run(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"limited-{suffix}"
    db_path = _make_db(tmp_path / "message_1.db", username)
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=username,
        display_name="Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    sources = SourceSnapshots(
        message_paths={"message/message_1.db": db_path},
        generation_by_db={"message/message_1.db": "gen-1"},
        session_db=None,
        contact_db=None,
    )
    stats = collect_conversation_messages(
        db,
        account.id,
        conversation,
        sources,
        names={},
        display_name_fn=lambda name, names: name,
        self_username="self",
        max_messages=1,
    )
    db.flush()
    assert stats.inserted == 1
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.last_local_id == 0
    assert cursor.reconcile_status == "reconciling"
    assert cursor.reconcile_local_id == 1

    stats2 = collect_conversation_messages(
        db,
        account.id,
        conversation,
        sources,
        names={},
        display_name_fn=lambda name, names: name,
        self_username="self",
        max_messages=1,
    )
    db.flush()
    assert stats2.inserted == 1
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.last_local_id == 2
    assert cursor.reconcile_status == "idle"
    assert cursor.reconcile_local_id is None
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    )
    assert count == 2



def test_bad_shard_does_not_block_healthy_shard(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"mixed-{suffix}"
    good_path = _make_db(tmp_path / "message_0.db", username)
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=username,
        display_name="Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    advance_cursor(
        db,
        account_id=account.id,
        conversation_id=conversation.id,
        source_db="message/message_bad.db",
        source_table="Msg_bad",
        last_local_id=5,
        last_create_time=1700000000,
        source_generation="bad:t0",
        table_generation=0,
        table_fingerprint="5:5",
    )
    sources = SourceSnapshots(
        message_paths={"message/message_0.db": good_path},
        generation_by_db={"message/message_0.db": "gen-1"},
        session_db=None,
        contact_db=None,
        errors={"message/message_bad.db": "snapshot missing"},
    )
    stats = collect_conversation_messages(
        db,
        account.id,
        conversation,
        sources,
        names={},
        display_name_fn=lambda name, names: name,
        self_username="self",
    )
    db.flush()
    assert stats.inserted == 2
    assert stats.partial is True
    from wechat_archive.db.models import SyncCursor

    bad = db.scalar(
        select(SyncCursor).where(
            SyncCursor.account_id == account.id,
            SyncCursor.source_db == "message/message_bad.db",
        )
    )
    good = db.scalar(
        select(SyncCursor).where(
            SyncCursor.account_id == account.id,
            SyncCursor.source_db == "message/message_0.db",
        )
    )
    assert bad.reconcile_status == "frozen"
    assert good is not None and good.reconcile_status == "idle"



def _make_db_with_ids(path, username, ids):
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE Name2Id(user_name TEXT PRIMARY KEY, is_session INTEGER)")
    conn.execute("INSERT INTO Name2Id(rowid, user_name, is_session) VALUES (1, 'self', 0)")
    conn.execute("INSERT INTO Name2Id(rowid, user_name, is_session) VALUES (2, 'other', 0)")
    conn.execute(
        f"""
        CREATE TABLE [{table}] (
            local_id INTEGER PRIMARY KEY, server_id INTEGER, local_type INTEGER,
            create_time INTEGER, real_sender_id INTEGER, message_content BLOB,
            WCDB_CT_message_content INTEGER, source BLOB, WCDB_CT_source INTEGER,
            sort_seq INTEGER, server_seq INTEGER
        )
        """
    )
    rows = [
        (local_id, 1000 + local_id, 1, 1700000000 + local_id, 2, f"m{local_id}", 0, "<msgsource/>", 0, 0, local_id)
        for local_id in ids
    ]
    conn.executemany(f"INSERT INTO [{table}] VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return str(path)


def test_low_id_insert_triggers_full_reconcile(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"lowid-{suffix}"
    db_path = _make_db_with_ids(tmp_path / "message_0.db", username, [10, 20])
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id, username=username, display_name="Chat",
        kind="private", is_group=False, last_message_preview="", unread_count=0,
    )
    db.add(conversation)
    db.flush()
    sources = SourceSnapshots(
        message_paths={"message/message_0.db": db_path},
        generation_by_db={"message/message_0.db": "gen-1"},
        session_db=None, contact_db=None,
    )
    first = collect_conversation_messages(
        db, account.id, conversation, sources, names={},
        display_name_fn=lambda name, names: name, self_username="self",
    )
    db.flush()
    assert first.inserted == 2

    conn = sqlite3.connect(db_path)
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    conn.execute(
        f"INSERT INTO [{table}] VALUES (15, 1015, 1, 1700000015, 2, 'm15', 0, '<msgsource/>', 0, 0, 15)"
    )
    conn.execute(
        f"INSERT INTO [{table}] VALUES (30, 1030, 1, 1700000030, 2, 'm30', 0, '<msgsource/>', 0, 0, 30)"
    )
    conn.commit()
    conn.close()

    second = collect_conversation_messages(
        db, account.id, conversation, sources, names={},
        display_name_fn=lambda name, names: name, self_username="self",
    )
    db.flush()
    assert second.inserted == 2
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    )
    assert count == 4


def test_missing_columns_freezes_cursor(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"badcols-{suffix}"
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    db_path = tmp_path / "message_0.db"
    conn = sqlite3.connect(db_path)
    conn.execute(f"CREATE TABLE [{table}] (local_id INTEGER PRIMARY KEY, local_type INTEGER)")
    conn.commit()
    conn.close()

    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id, username=username, display_name="Chat",
        kind="private", is_group=False, last_message_preview="", unread_count=0,
    )
    db.add(conversation)
    db.flush()
    advance_cursor(
        db, account_id=account.id, conversation_id=conversation.id,
        source_db="message/message_0.db", source_table=table,
        last_local_id=1, last_create_time=1700000000,
        source_generation="gen:t0", table_generation=0, table_fingerprint="1:1",
    )
    sources = SourceSnapshots(
        message_paths={"message/message_0.db": str(db_path)},
        generation_by_db={"message/message_0.db": "gen"},
        session_db=None, contact_db=None,
    )
    stats = collect_conversation_messages(
        db, account.id, conversation, sources, names={},
        display_name_fn=lambda name, names: name, self_username="self",
    )
    db.flush()
    assert stats.partial is True
    cursor = db.scalar(
        select(SyncCursor).where(
            SyncCursor.account_id == account.id,
            SyncCursor.source_db == "message/message_0.db",
        )
    )
    assert cursor.reconcile_status == "frozen"



def test_in_place_server_id_change_bumps_generation_and_preserves_old(db, tmp_path):
    suffix = uuid.uuid4().hex[:10]
    username = f"rebuild-{suffix}"
    db_path = _make_db_with_ids(tmp_path / "message_0.db", username, [1])
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id, username=username, display_name="Chat",
        kind="private", is_group=False, last_message_preview="", unread_count=0,
    )
    db.add(conversation)
    db.flush()
    sources = SourceSnapshots(
        message_paths={"message/message_0.db": db_path},
        generation_by_db={"message/message_0.db": "gen-1"},
        session_db=None, contact_db=None,
    )
    first = collect_conversation_messages(
        db, account.id, conversation, sources, names={},
        display_name_fn=lambda name, names: name, self_username="self",
    )
    db.flush()
    assert first.inserted == 1

    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    cursor.last_full_reconcile_at = None
    db.flush()

    conn = sqlite3.connect(db_path)
    table = "Msg_" + hashlib.md5(username.encode()).hexdigest()
    conn.execute(f"UPDATE [{table}] SET server_id = 2001, message_content = 'new' WHERE local_id = 1")
    conn.commit()
    conn.close()

    second = collect_conversation_messages(
        db, account.id, conversation, sources, names={},
        display_name_fn=lambda name, names: name, self_username="self",
    )
    db.flush()
    assert second.inserted == 1
    count = db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    )
    assert count == 2
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.reconcile_status == "idle"
    assert cursor.table_generation == 1
