from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wechat_mobile_office_archive.archive.metadata import MetadataStats
from wechat_mobile_office_archive.archive.service import AccountPaths, CollectionStats, SourceSnapshots
from wechat_mobile_office_archive.db.models import (
    AppSetting,
    Account,
    Channel,
    ChannelRun,
    ChannelSource,
    Conversation,
    RunLog,
)
from wechat_mobile_office_archive.worker import executor
from wechat_mobile_office_archive.worker.executor import execute_run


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
    log_messages = db.scalars(
        select(RunLog.message).where(RunLog.run_id == run.id).order_by(RunLog.id)
    ).all()
    assert "正在为微信数据库创建快照" in log_messages
    assert "正在同步账号联系人和会话信息" in log_messages
    assert "开始采集 1 个会话" in log_messages
    assert any(message.startswith("开始采集会话 ") for message in log_messages)
    assert any(message.startswith("会话 ") and "采集完成" in message for message in log_messages)
    assert any(message.startswith("采集汇总：") for message in log_messages)
    assert all("set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1" not in message for message in log_messages)


def test_execute_missing_run_is_failed():
    outcome = execute_run(999999999)
    assert outcome.status == "failed"



@pytest.mark.parametrize(
    "allow_copy,shard_errors,expected",
    [
        (False, {}, "partial"),
        (True, {}, "success"),
        (True, {"message/message_0.db": "WAL 覆盖范围无法验证"}, "partial"),
    ],
)
def test_copy_opt_in_does_not_override_shard_errors(
    db, tmp_path, monkeypatch, allow_copy, shard_errors, expected
):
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
            contact_db=None, quality="partial", errors=shard_errors,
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
    settings = executor.get_settings().model_copy(update={"allow_partial_snapshot": allow_copy})
    monkeypatch.setattr(executor, "get_settings", lambda: settings)
    policy = db.get(AppSetting, "snapshot_policy")
    if policy is None:
        policy = AppSetting(key="snapshot_policy", value={})
        db.add(policy)
    policy.value = {"allow_partial_snapshot": allow_copy}
    db.commit()
    outcome = execute_run(run.id, "worker-test")
    assert outcome.status == expected
    if shard_errors:
        assert "WAL 覆盖范围无法验证" in outcome.error
    elif not allow_copy:
        assert outcome.error == "复制快照的一致性范围有限"
        assert "set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1" not in outcome.error
    elif allow_copy:
        logs = db.scalars(
            select(RunLog.message).where(RunLog.run_id == run.id)
        ).all()
        assert "已根据当前设置接受复制快照" in logs
        assert all("set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1" not in message for message in logs)
    db.delete(db.get(AppSetting, "snapshot_policy"))
    db.commit()
