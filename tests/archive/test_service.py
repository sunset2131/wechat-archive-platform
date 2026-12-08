from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select, text

from wechat_mobile_office_archive.archive import service
from wechat_mobile_office_archive.archive.cursors import advance_cursor
from wechat_mobile_office_archive.archive.metadata import MetadataStats
from wechat_mobile_office_archive.archive.service import AccountPaths, SourceSnapshots, collect_conversation_messages
from wechat_mobile_office_archive.collector.snapshot import Snapshotter
from wechat_mobile_office_archive.db.models import Account, Channel, ChannelRun, ChannelSource, Conversation, Message, RunLog, SyncCursor
from wechat_mobile_office_archive.db.session import advisory_session, session_scope
from wechat_mobile_office_archive.worker.lease import RunLeaseGuard
from wechat_mobile_office_archive.worker import executor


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


def _synthetic_conversation(db, username):
    account = Account(wxid=f"wxid_{uuid.uuid4().hex}", display_name="Test")
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id, username=username, display_name="Chat",
        kind="private", is_group=False,
    )
    db.add(conversation)
    db.flush()
    return account, conversation


@pytest.mark.parametrize("revoked_count", [0, 1, 2])
def test_merged_run_shares_scan_and_credits_only_authorized_runs(db, tmp_path, monkeypatch, revoked_count):
    account, first = _synthetic_conversation(db, "batch-first")
    shared = Conversation(account_id=account.id, username="batch-shared", display_name="Shared", kind="private")
    third = Conversation(account_id=account.id, username="batch-third", display_name="Third", kind="private")
    db.add_all([shared, third])
    db.flush()
    channels = [
        Channel(account_id=account.id, name=name, slug=f"{account.wxid}-{name}", enabled=True)
        for name in ("first", "second")
    ]
    db.add_all(channels)
    db.flush()
    expires = datetime.now(timezone.utc) + timedelta(seconds=120)
    runs = []
    for channel, scope in zip(channels, ((first, shared), (shared, third))):
        for conversation in scope:
            db.add(ChannelSource(
                account_id=account.id, channel_id=channel.id, conversation_id=conversation.id,
            ))
        run = ChannelRun(
            channel_id=channel.id, trigger_type="schedule", status="running", lease_owner="batch-test",
            lease_expires_at=expires, lease_generation=1, whitelist_version=channel.whitelist_version,
            collection_batch_id=account.wxid[5:], collection_batch_size=2,
        )
        db.add(run)
        runs.append(run)
    db.flush()
    ids = [run.id for run in runs]
    db.commit()

    paths = {
        f"message/message_{i}.db": _make_db(tmp_path / f"message_{i}.db", conv.username)
        for i, conv in enumerate((first, shared, third))
    }
    snapshot_calls = []
    metadata_calls = []
    scanned = []

    def snapshot(*args, **kwargs):
        snapshot_calls.append(True)
        return SourceSnapshots(paths, dict.fromkeys(paths, "gen"), None, None)

    def metadata(*args):
        metadata_calls.append(True)
        return MetadataStats(contacts=0, conversations=3, contact_source_ok=True, session_source_ok=True)

    def collect(db, account_id, conversation, sources, **kwargs):
        scanned.append(conversation.id)
        return collect_conversation_messages(db, account_id, conversation, sources, batch_size=1, **kwargs)

    read = service.read_table_batch

    def read_and_revoke(table, *, after_local_id, **kwargs):
        if revoked_count and table.source_db == "message/message_1.db" and after_local_id == 1:
            with session_scope() as edit:
                for original in channels[:revoked_count]:
                    channel = edit.get(Channel, original.id, with_for_update=True)
                    channel.whitelist_version += 1
                    edit.execute(delete(ChannelSource).where(
                        ChannelSource.channel_id == channel.id, ChannelSource.conversation_id == shared.id,
                    ))
        return read(table, after_local_id=after_local_id, **kwargs)

    monkeypatch.setattr(executor, "discover_account_paths", lambda: [
        AccountPaths(account.wxid, tmp_path, tmp_path / "synthetic-keys.json", tmp_path),
    ])
    monkeypatch.setattr(executor, "snapshot_sources", snapshot)
    monkeypatch.setattr(executor, "sync_account_metadata", metadata)
    monkeypatch.setattr(executor, "collect_conversation_messages", collect)
    monkeypatch.setattr(service, "read_table_batch", read_and_revoke)

    outcomes = executor.execute_runs(ids, "batch-test")
    assert snapshot_calls == [True] and metadata_calls == [True]
    assert scanned == ([first.id, shared.id] if revoked_count == 2 else [first.id, shared.id, third.id])
    assert [outcomes[ident].status for ident in ids] == ["partial"] * revoked_count + ["success"] * (2 - revoked_count)
    db.expire_all()
    assert [db.get(ChannelRun, ident).messages_inserted for ident in ids] == [
        3 if revoked_count else 4, 1 if revoked_count == 2 else 4,
    ]
    assert [db.get(ChannelRun, ident).messages_in_scope for ident in ids] == [
        2 if revoked_count else 4, 0 if revoked_count == 2 else 4,
    ]
    db_messages = db.scalar(select(func.count()).select_from(Message).where(Message.account_id == account.id))
    assert db_messages == (3 if revoked_count == 2 else 6)
    if revoked_count == 2:
        cursor = db.scalar(select(SyncCursor).where(
            SyncCursor.account_id == account.id,
            SyncCursor.source_db == "message/message_1.db",
        ))
        assert cursor.reconcile_status == "reconciling"
        assert cursor.reconcile_local_id == 1
    visible_ids = {
        row.context["conversation_id"]
        for row in db.scalars(select(RunLog).where(RunLog.run_id == ids[0]))
        if "conversation_id" in row.context
    }
    assert visible_ids == {first.id, shared.id}


def test_unverified_wal_freezes_cursor_without_hiding_error(db, tmp_path):
    account, conversation = _synthetic_conversation(db, "wal-conversation")
    shard = "message/message_0.db"
    source = tmp_path / "source"
    (source / "message").mkdir(parents=True)
    db_path = Path(_make_db(source / shard, conversation.username))
    keys = tmp_path / "synthetic-keys.json"
    keys.write_text(json.dumps({shard: {"enc_key": "00" * 32}}))
    paths = AccountPaths(account.wxid, source, keys, tmp_path)
    with Snapshotter(encrypted=False, temp_root=tmp_path) as collector:
        snapshots = service.snapshot_sources(paths, collector)
        first = collect_conversation_messages(
            db, account.id, conversation, snapshots, {}, lambda name, _: name, "self"
        )
        assert first.inserted == 2

    table = "Msg_" + hashlib.md5(conversation.username.encode()).hexdigest()
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute(
            f"INSERT INTO [{table}] VALUES (3, 102, 1, 1700000002, 2, 'wal only', 0, NULL, 0, 0, 0)"
        )
        conn.commit()
        replica = tmp_path / "replica"
        (replica / "message").mkdir(parents=True)
        (replica / shard).write_bytes(db_path.read_bytes())
        wal = bytearray(db_path.with_name(db_path.name + "-wal").read_bytes())
        wal[48] ^= 1
        (replica / (shard + "-wal")).write_bytes(wal)

    with Snapshotter(encrypted=False, temp_root=tmp_path) as collector:
        snapshots = service.snapshot_sources(AccountPaths(account.wxid, replica, keys, tmp_path), collector)
        failed = collect_conversation_messages(
            db, account.id, conversation, snapshots, {}, lambda name, _: name, "self"
        )
        assert "WAL 覆盖范围无法验证" in snapshots.errors[shard]
        assert shard not in snapshots.message_paths
        assert failed.partial and failed.inserted == 0
        cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
        assert cursor.last_local_id == 2
        assert cursor.reconcile_status == "frozen"


def test_batch_checkpoint_releases_run_lock_and_resumes_after_interruption(db, tmp_path, monkeypatch):
    account, conversation = _synthetic_conversation(db, "resumable-conversation")
    shard = "message/message_0.db"
    source = _make_db(tmp_path / "message_0.db", conversation.username)
    snapshots = SourceSnapshots({shard: source}, {shard: "gen"}, None, None)
    channel = Channel(account_id=account.id, name="Synthetic", slug=f"{account.wxid}-channel")
    db.add(channel)
    db.flush()
    run = ChannelRun(
        channel_id=channel.id, trigger_type="manual", status="running", lease_owner="synthetic-worker",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
        lease_generation=1, whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    db.flush()
    db.commit()
    guard = RunLeaseGuard(run.id, run.lease_owner, run.lease_generation, run.whitelist_version)
    read = service.read_table_batch

    def interrupt_second_batch(*args, after_local_id, **kwargs):
        if after_local_id == 1:
            with session_scope() as observer:
                cursor = observer.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
                assert cursor.reconcile_local_id == 1
                stored_run = observer.get(ChannelRun, run.id)
                assert stored_run.messages_seen == 1 and stored_run.messages_inserted == 1
                observer.execute(text("SET LOCAL lock_timeout = '500ms'"))
                observer.execute(
                    text("UPDATE channel_runs SET lease_expires_at = clock_timestamp() + interval '120s' WHERE id = :id"),
                    {"id": run.id},
                )
            raise RuntimeError("synthetic interruption after checkpoint")
        return read(*args, after_local_id=after_local_id, **kwargs)

    def collect():
        with advisory_session(service.collection_lock_key(account.id)) as writer:
            return collect_conversation_messages(
                writer, account.id, conversation, snapshots, {}, lambda name, _: name, "self",
                batch_size=1, guard=guard, commit_batches=True,
            )

    with monkeypatch.context() as patch:
        patch.setattr(service, "read_table_batch", interrupt_second_batch)
        with pytest.raises(RuntimeError, match="synthetic interruption"):
            collect()
    assert collect().inserted == 1
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.last_local_id == 2 and cursor.reconcile_status == "idle"
    assert db.scalar(select(func.count()).select_from(Message).where(Message.account_id == account.id)) == 2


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
    from wechat_mobile_office_archive.db.models import SyncCursor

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
