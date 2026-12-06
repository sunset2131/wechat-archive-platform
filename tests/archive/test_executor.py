from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from wechat_archive.archive.metadata import MetadataStats
from wechat_archive.archive.service import AccountPaths, CollectionStats, SourceSnapshots
from wechat_archive.db.models import (
    Account,
    Channel,
    ChannelRun,
    ChannelSource,
    Conversation,
)
from wechat_archive.worker import executor
from wechat_archive.worker.executor import execute_run


class _DummySnapshotter:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_execute_run_success(db, tmp_path, monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    channel = Channel(
        name=f"Channel {suffix}",
        slug=f"channel-{suffix}",
        account_id=account.id,
        enabled=True,
        interval_minutes=10,
        whitelist_version=1,
    )
    db.add(channel)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username=f"chat_{suffix}",
        display_name="Chat",
        kind="private",
        is_group=False,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    db.add(
        ChannelSource(
            channel_id=channel.id,
            conversation_id=conversation.id,
            account_id=account.id,
            last_known_name="Chat",
        )
    )
    run = ChannelRun(
        channel_id=channel.id,
        trigger_type="manual",
        status="running",
        lease_owner="worker-test",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
        lease_generation=1,
        whitelist_version=1,
    )
    db.add(run)
    db.flush()
    db.commit()

    monkeypatch.setattr(
        executor,
        "discover_account_paths",
        lambda: [
            AccountPaths(
                wxid=account.wxid,
                db_dir=tmp_path,
                keys_file=tmp_path / "keys.json",
                decrypted_dir=tmp_path,
            )
        ],
    )
    monkeypatch.setattr(executor, "Snapshotter", _DummySnapshotter)
    monkeypatch.setattr(
        executor,
        "snapshot_sources",
        lambda paths, snapshotter, db=None, account_id=None: SourceSnapshots(
            message_paths={}, generation_by_db={}, session_db=None, contact_db=None
        ),
    )
    monkeypatch.setattr(
        executor,
        "sync_account_metadata",
        lambda db, account_id, sources: MetadataStats(
            contacts=0, conversations=0, contact_source_ok=True, session_source_ok=True
        ),
    )
    monkeypatch.setattr(
        executor,
        "collect_conversation_messages",
        lambda *args, **kwargs: CollectionStats(
            conversations=1, seen=3, inserted=2
        ),
    )

    outcome = execute_run(run.id, "worker-test")
    db.expire_all()
    stored_run = db.get(ChannelRun, run.id)
    stored_channel = db.get(Channel, channel.id)
    assert outcome.status == "success", outcome.error
    assert stored_run.status == "success"
    assert stored_run.messages_seen == 3
    assert stored_run.messages_inserted == 2
    assert stored_channel.last_status == "success"
    assert stored_channel.last_inserted == 2
    assert stored_run.log_count >= 1
    assert stored_run.messages_in_scope == 0


def test_execute_missing_run_is_failed():
    outcome = execute_run(999999999)
    assert outcome.status == "failed"



def test_partial_snapshot_marks_run_partial(db, tmp_path, monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    channel = Channel(
        name=f"Channel {suffix}", slug=f"channel-{suffix}",
        account_id=account.id, enabled=True, interval_minutes=10,
        whitelist_version=1,
    )
    db.add(channel)
    db.flush()
    run = ChannelRun(
        channel_id=channel.id, trigger_type="manual", status="running",
        lease_owner="worker-test",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
        lease_generation=1, whitelist_version=1,
    )
    db.add(run)
    db.flush()
    db.commit()

    monkeypatch.setattr(
        executor, "discover_account_paths",
        lambda: [AccountPaths(wxid=account.wxid, db_dir=tmp_path, keys_file=tmp_path / "k", decrypted_dir=tmp_path)],
    )
    monkeypatch.setattr(executor, "Snapshotter", _DummySnapshotter)
    monkeypatch.setattr(
        executor, "snapshot_sources",
        lambda paths, snapshotter, db=None, account_id=None: SourceSnapshots(
            message_paths={}, generation_by_db={}, session_db=None,
            contact_db=None, quality="partial",
        ),
    )
    monkeypatch.setattr(
        executor, "sync_account_metadata",
        lambda db, account_id, sources: MetadataStats(
            contacts=0, conversations=0, contact_source_ok=True, session_source_ok=True
        ),
    )
    monkeypatch.setattr(
        executor, "collect_conversation_messages",
        lambda *args, **kwargs: CollectionStats(conversations=1, seen=0, inserted=0),
    )
    outcome = execute_run(run.id, "worker-test")
    assert outcome.status == "partial"
