from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from wechat_mobile_office_archive.archive.mobile_office import (
    _raw_message,
    collect_mobile_office_conversation,
)
from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import (
    Account,
    Channel,
    ChannelRun,
    ChannelSource,
    Conversation,
    Message,
    SyncCursor,
)
from wechat_mobile_office_archive.mobile_office.reader import (
    MobileOfficeAccount,
    MobileOfficeMessage,
    MobileOfficeReadError,
    MobileOfficeReadPage,
    MobileOfficeTableFingerprint,
)
from wechat_mobile_office_archive.worker.executor import execute_run
from wechat_mobile_office_archive.worker.lease import LeaseLost


class FakeReader:
    def __init__(
        self,
        *,
        changed=False,
        fail=False,
        fail_after=None,
        page_limit=500,
        new_generation=False,
        id_prefix="",
    ):
        self.fingerprint = MobileOfficeTableFingerprint("file-1", 3, 21 if changed else 12, "sql-hash")
        self.fail = fail
        self.fail_after = fail_after
        self.page_limit = page_limit
        self.new_generation = new_generation
        self.id_prefix = id_prefix

    def table_fingerprint(self, account_id, group_id):
        if self.fail:
            raise MobileOfficeReadError("SQLITE_BUSY")
        return self.fingerprint

    def table_anchor(self, account_id, group_id, local_id):
        return local_id, f"{self.id_prefix}msg-{local_id}"

    def read_messages(self, account_id, group_id, after_local_id, limit, *, upper_local_id=None):
        if self.fail_after is not None and after_local_id >= self.fail_after:
            raise MobileOfficeReadError("SQLITE_BUSY")
        ids = (1, 2, 3, 4) if self.new_generation else (1, 2)
        if upper_local_id is None:
            upper_local_id = ids[-1]
        items = [
            MobileOfficeMessage(
                local_id,
                f"{self.id_prefix}msg-{local_id}",
                1796700000000 + local_id,
                "participant-1",
                "Member",
                False,
                "text",
                0,
                "text",
                f"message {local_id}",
                {"source": "mobile_office", "content_type": "text"},
                f"message {local_id}",
                "text",
            )
            for local_id in ids
            if after_local_id < local_id <= upper_local_id
        ][: min(limit, self.page_limit)]
        return MobileOfficeReadPage(
            items,
            items[-1].local_id if items else after_local_id,
            bool(items and any(items[-1].local_id < item <= upper_local_id for item in ids)),
            len(items),
            self.fingerprint,
            items[-1].external_id if items else None,
            upper_local_id,
            f"{self.id_prefix}msg-{after_local_id}" if after_local_id in ids else None,
        )


def _seed_mobile(db):
    source_identity = f"mobile-office:v1:{uuid.uuid4().hex}"
    account = Account(
        wxid=source_identity,
        source_type="mobile_office",
        source_identity=source_identity,
        display_name="移动办公账号",
        db_dir=None,
    )
    db.add(account)
    db.flush()
    conversation = Conversation(
        account_id=account.id,
        username="mobile-office-group:12345",
        display_name="验收群",
        kind="group",
        is_group=True,
        last_message_preview="",
        unread_count=0,
    )
    db.add(conversation)
    db.flush()
    return account, conversation


def test_collection_leaves_messages_added_during_paging_for_the_next_run(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    class AppendingReader(FakeReader):
        def read_messages(self, *args, **kwargs):
            page = super().read_messages(*args, **kwargs)
            self.new_generation = True
            return page

    reader = AppendingReader(page_limit=1)
    monkeypatch.setattr(mobile_office, "_reader", lambda: reader)
    account, conversation = _seed_mobile(db)

    first = collect_mobile_office_conversation(db, account, conversation)
    second = collect_mobile_office_conversation(db, account, conversation)

    assert (first.inserted, second.inserted) == (2, 2)


def test_worker_dispatches_mobile_channel_and_updates_run_progress(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader(page_limit=1))
    account, conversation = _seed_mobile(db)
    channel = Channel(name="Mobile fixture", slug=uuid.uuid4().hex, account_id=account.id)
    db.add(channel)
    db.flush()
    db.add(ChannelSource(
        channel_id=channel.id, account_id=account.id, conversation_id=conversation.id,
    ))
    run = ChannelRun(
        channel_id=channel.id, trigger_type="manual", status="running",
        lease_owner="mobile-test", lease_generation=1,
        lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=2),
        whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    db.commit()

    outcome = execute_run(run.id, "mobile-test")
    db.refresh(run)

    assert outcome.status == "success"
    assert (run.messages_seen, run.messages_inserted, run.messages_in_scope) == (2, 2, 2)


def test_mobile_account_discovery_is_idempotent(db, monkeypatch, tmp_path):
    from wechat_mobile_office_archive.services import accounts

    identity = f"mobile-office:v1:{uuid.uuid4().hex}"
    source = MobileOfficeAccount(identity, "Test Mobile Office", tmp_path)

    class Reader:
        def list_accounts(self):
            return [source]

    settings = get_settings()
    monkeypatch.setattr(settings, "mobile_office_data_dir", tmp_path)
    monkeypatch.setattr(accounts, "reader_for_platform", Reader)

    first, = accounts.sync_mobile_office_account_rows(db)
    second, = accounts.sync_mobile_office_account_rows(db)

    assert first.id == second.id
    assert first.source_type == "mobile_office"
    assert first.source_identity == identity


def test_mobile_office_collects_messages_and_deduplicates_replays(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader())
    account, conversation = _seed_mobile(db)

    first = collect_mobile_office_conversation(db, account, conversation)
    replay = collect_mobile_office_conversation(db, account, conversation)

    assert first.inserted == 2
    assert replay.inserted == 0
    assert db.scalar(select(func.count()).select_from(Message).where(Message.account_id == account.id)) == 2
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.last_local_id == 2
    assert cursor.last_source_message_id == "msg-2"
    assert cursor.reconcile_status == "idle"
    assert db.scalar(select(Message.create_time).where(Message.account_id == account.id)).microsecond == 1000


def test_table_rebuild_reconciles_from_zero_and_preserves_external_ids(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader())
    account, conversation = _seed_mobile(db)
    collect_mobile_office_conversation(db, account, conversation)

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader(changed=True))
    rebuilt = collect_mobile_office_conversation(db, account, conversation)

    assert rebuilt.inserted == 0
    assert db.scalar(select(func.count()).select_from(Message).where(Message.account_id == account.id)) == 2
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.table_generation == 1
    assert cursor.reconcile_status == "idle"


def test_interrupted_reconcile_restarts_at_zero_after_another_rebuild(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(
        mobile_office,
        "_reader",
            lambda: FakeReader(
                page_limit=2,
                fail_after=2,
                new_generation=True,
                id_prefix="old-",
            ),
    )
    account, conversation = _seed_mobile(db)

    first_page = collect_mobile_office_conversation(db, account, conversation)
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert first_page.inserted == 2
    assert first_page.errors
    assert cursor.reconcile_status == "frozen"
    assert cursor.reconcile_local_id == 2

    monkeypatch.setattr(
        mobile_office,
        "_reader",
        lambda: FakeReader(
            changed=True,
            new_generation=True,
            id_prefix="new-",
        ),
    )
    restarted = collect_mobile_office_conversation(db, account, conversation)

    assert restarted.inserted == 4
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.reconcile_status == "idle"
    assert cursor.last_local_id == 4
    assert db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    ) == 6


def test_unavailable_source_freezes_existing_cursor(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader())
    account, conversation = _seed_mobile(db)
    collect_mobile_office_conversation(db, account, conversation)
    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader(fail=True))

    result = collect_mobile_office_conversation(db, account, conversation)

    assert result.errors
    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.reconcile_status == "frozen"


def test_failed_source_read_does_not_freeze_after_lease_loss(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader())
    account, conversation = _seed_mobile(db)
    collect_mobile_office_conversation(db, account, conversation)
    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader(fail=True))

    class LostLease:
        def checkpoint(self, *_args):
            raise LeaseLost("lease lost")

    with pytest.raises(LeaseLost, match="lease lost"):
        collect_mobile_office_conversation(
            db, account, conversation, guard=LostLease()
        )
    db.rollback()

    cursor = db.scalar(select(SyncCursor).where(SyncCursor.account_id == account.id))
    assert cursor.reconcile_status == "idle"


def test_media_api_rejects_mobile_office_channels(client, db, monkeypatch):
    from wechat_mobile_office_archive.api import routes

    monkeypatch.setattr(routes, "sync_mobile_office_account_rows", lambda _db: [])
    account, _conversation = _seed_mobile(db)
    channel = Channel(
        name="Mobile Office",
        slug=f"mobile-office-{uuid.uuid4().hex[:10]}",
        account_id=account.id,
    )
    db.add(channel)
    db.flush()
    db.commit()

    settings = get_settings()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
        headers={"Origin": "http://testserver"},
    )
    headers = {
        "X-CSRF-Token": login.json()["csrf"],
        "Origin": "http://testserver",
    }
    warmup = client.get(f"/api/v1/channels/{channel.id}/media-warmup")
    backfill = client.post(f"/api/v1/channels/{channel.id}/media-backfill/start", headers=headers)

    assert warmup.status_code == 409
    assert "Mobile Office" in warmup.json()["detail"]
    assert backfill.status_code == 409


def test_conflict_rolls_back_other_rows_in_the_same_page(db, monkeypatch):
    from wechat_mobile_office_archive.archive import mobile_office
    from wechat_mobile_office_archive.archive.writer import upsert_message

    monkeypatch.setattr(mobile_office, "_reader", lambda: FakeReader())
    account, conversation = _seed_mobile(db)
    existing = upsert_message(
        db,
        account.id,
        conversation.id,
        _raw_message(
            FakeReader().read_messages(account.source_identity, "12345", 1, 1).items[0],
            "messageGroup_12345",
            "mobile-office:0",
        ),
    )
    db.flush()
    existing_message = db.get(Message, existing.message_id)
    existing_message.content_text = "different content"
    existing_message.content_hash = "conflicting-payload"
    db.flush()

    result = collect_mobile_office_conversation(db, account, conversation)

    assert result.errors
    assert db.scalar(
        select(func.count()).select_from(Message).where(Message.account_id == account.id)
    ) == 1
    assert db.scalar(
        select(SyncCursor).where(SyncCursor.account_id == account.id)
    ) is None
