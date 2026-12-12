from __future__ import annotations

import json
import struct
import uuid
import zlib
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from wechat_mobile_office_archive.archive.mobile_office import (
    _raw_message,
    collect_mobile_office_conversation,
)
from wechat_mobile_office_archive.collector.media import DecodeResult
from wechat_mobile_office_archive.config import get_settings
from wechat_mobile_office_archive.db.models import (
    Account,
    Channel,
    ChannelRun,
    ChannelSource,
    Conversation,
    MediaAsset,
    MediaBackfill,
    Message,
    MessageMedia,
    MessageRaw,
    SyncCursor,
)
from wechat_mobile_office_archive.db.session import session_scope, try_advisory_session
from wechat_mobile_office_archive.mobile_office.reader import (
    MobileOfficeAccount,
    MobileOfficeMessage,
    MobileOfficeReadError,
    MobileOfficeReadPage,
    MobileOfficeTableFingerprint,
)
from wechat_mobile_office_archive.worker.executor import execute_run
from wechat_mobile_office_archive.worker.lease import LeaseLost
from wechat_mobile_office_archive.worker import media_backfill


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


def test_mobile_office_media_api_allows_backfill_and_rejects_warmup(client, db, monkeypatch):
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
    assert backfill.status_code == 200, backfill.text
    job = db.get(MediaBackfill, backfill.json()["id"])
    job.status = "completed"
    db.commit()


@pytest.fixture
def mobile_image_queue(db):
    account, conversation = _seed_mobile(db)
    message = Message(
        account_id=account.id, conversation_id=conversation.id, source_db="mobile-office/DataBases_msg.db",
        source_table="messageGroup_12345", source_generation="mobile-office:0", local_id=1,
        local_type=3, base_type=3, sub_type=0, create_time=datetime.now(timezone.utc),
        sender_username="synthetic", sender_display_name="Synthetic", msg_type="image",
        content_text="[图片]", content_json={"source": "mobile_office", "content_type": "image/png"},
        content_hash=uuid.uuid4().hex,
    )
    db.add(message)
    db.flush()
    db.add(MessageRaw(message_id=message.id, content_raw='{"file":"synthetic.png"}'))

    def subscribe(*, enabled=True):
        channel = Channel(name="Mobile image test", slug=f"mobile-media-{uuid.uuid4().hex}",
                          account_id=account.id, enabled=enabled)
        db.add(channel)
        db.flush()
        db.add(ChannelSource(channel_id=channel.id, account_id=account.id,
                             conversation_id=conversation.id, last_known_name="Synthetic"))
        db.commit()
        return channel.id

    db.commit()
    try:
        yield message.id, subscribe
    finally:
        db.rollback()
        with session_scope() as cleanup:
            cleanup.execute(delete(Channel).where(Channel.account_id == account.id))
            cleanup.execute(delete(Account).where(Account.id == account.id))


def _new_media_job(channel_id, *, status="pending", retry_failed=False):
    with session_scope() as db:
        channel = db.get(Channel, channel_id)
        job = MediaBackfill(channel_id=channel_id, status=status, retry_failed=retry_failed,
                            whitelist_version=channel.whitelist_version)
        db.add(job)
        db.flush()
        return job.id


def _original_status(db, message_id):
    return db.scalar(select(MessageMedia.status).where(
        MessageMedia.message_id == message_id, MessageMedia.variant == "original"
    ))


def _png_fixture() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0\xff"))
        + chunk(b"IEND", b"")
    )


def test_mobile_worker_archives_local_png_without_network(db, monkeypatch, tmp_path, mobile_image_queue):
    from wechat_mobile_office_archive.archive.media import resolve_asset_path
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    subscribe()
    image = _png_fixture()
    account_dir = tmp_path / "account"
    cache = account_dir / "temp"
    cache.mkdir(parents=True)
    original = cache / "synthetic.png"
    original.write_bytes(image)
    raw = db.get(MessageRaw, message_id)
    raw.content_raw = json.dumps({"hdFile": {"localUrl": str(original), "fileSize": len(image),
                                             "fileUrl": "https://d.andfx.net/unused"}})
    db.commit()
    monkeypatch.setattr(get_settings(), "media_dir", tmp_path / "archive")
    monkeypatch.setattr(media_backfill, "_mobile_account_dir", lambda _: account_dir)
    monkeypatch.setattr(media, "_download_original", lambda *_: pytest.fail("unexpected outbound request"))

    assert media_backfill.process_mobile_office_media_once()
    asset = db.scalar(select(MediaAsset).join(MessageMedia, MessageMedia.asset_id == MediaAsset.id)
                      .where(MessageMedia.message_id == message_id, MessageMedia.variant == "original"))
    assert asset is not None
    assert resolve_asset_path(asset).read_bytes() == image
    assert (asset.width, asset.height) == (1, 1)
    stored = db.scalar(select(MessageMedia).where(
        MessageMedia.message_id == message_id, MessageMedia.variant == "original"))
    assert stored.source == "local"
    assert not media_backfill.process_mobile_office_media_once()


def test_mobile_worker_persists_cdn_provenance_for_non_original(
    db, monkeypatch, tmp_path, mobile_image_queue,
):
    from wechat_mobile_office_archive.archive.media import message_media_payloads
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    subscribe()
    monkeypatch.setattr(get_settings(), "media_dir", tmp_path / "archive")
    monkeypatch.setattr(
        media,
        "resolve_mobile_office_image",
        lambda *_args, **_kwargs: media.MobileOfficeMediaResult(
            original=DecodeResult(
                "available", _png_fixture(), "image/png", 1, 1, source="cdn"
            )
        ),
    )

    assert media_backfill.process_mobile_office_media_once()
    stored = db.scalar(select(MessageMedia).where(
        MessageMedia.message_id == message_id, MessageMedia.variant == "original"))
    assert stored.status == "available"
    assert stored.source == "cdn"
    payloads = message_media_payloads(db, [message_id])
    assert [item["source"] for item in payloads[message_id]] == ["cdn"]
    assert not media_backfill.process_mobile_office_media_once()


def test_mobile_auto_backfill_respects_pause_and_overlapping_channel(db, monkeypatch, mobile_image_queue):
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    paused_channel_id = subscribe()
    _new_media_job(paused_channel_id, status="paused")
    disabled_channel_id = subscribe(enabled=False)
    attempts = []

    def resolve(*args, **kwargs):
        attempts.append(True)
        return media.MobileOfficeMediaResult(DecodeResult("not_downloaded"), None)

    monkeypatch.setattr(media, "resolve_mobile_office_image", resolve)
    assert not media_backfill.process_mobile_office_media_once()
    assert not attempts

    with session_scope() as session:
        channel = session.get(Channel, disabled_channel_id)
        channel.enabled = True
        channel.content_regex_enabled = True
        channel.content_regex = "never shown"
    assert media_backfill.process_mobile_office_media_once()
    assert _original_status(db, message_id) == "not_downloaded"
    assert not media_backfill.process_mobile_office_media_once()
    assert len(attempts) == 1


def test_mobile_publish_error_records_retryable_state_and_advances_queue(
    db, monkeypatch, mobile_image_queue,
):
    from wechat_mobile_office_archive.archive import media as archive_media
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    subscribe()
    monkeypatch.setattr(
        media_backfill,
        "_mobile_account_dir",
        lambda _: None,
    )
    monkeypatch.setattr(
        media,
        "resolve_mobile_office_image",
        lambda *_args, **_kwargs: media.MobileOfficeMediaResult(
            original=media.DecodeResult(
                "available", data=_png_fixture(), mime_type="image/png", width=1, height=1
            )
        ),
    )
    monkeypatch.setattr(archive_media, "_save_decoded", lambda *_: (_ for _ in ()).throw(OSError()))

    assert media_backfill.process_mobile_office_media_once()
    db.expire_all()
    assert _original_status(db, message_id) == "decode_failed"
    assert not media_backfill.process_mobile_office_media_once()


def test_mobile_manual_backfill_yields_on_busy_claim_and_retries_on_disabled_channel(
    db, monkeypatch, mobile_image_queue,
):
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    channel_id = subscribe(enabled=False)
    db.add(MessageMedia(message_id=message_id, variant="original", status="not_downloaded"))
    db.commit()
    job_id = _new_media_job(channel_id, retry_failed=True)
    worker = "mobile-backfill-test"
    attempts = []

    def resolve(*args, **kwargs):
        attempts.append(True)
        return media.MobileOfficeMediaResult(DecodeResult("decode_failed"), None)

    monkeypatch.setattr(media, "resolve_mobile_office_image", resolve)
    with session_scope() as session:
        assert media_backfill.claim_media_backfill(session, worker) == job_id
    with try_advisory_session(f"mobile-office-image:{message_id}") as (_, acquired):
        assert acquired
        assert not media_backfill.execute_media_backfill(job_id, worker)
    db.expire_all()
    job = db.get(MediaBackfill, job_id)
    assert job.status == "pending"
    assert job.checkpoint_message_id is None
    assert not attempts
    db.commit()

    with session_scope() as session:
        assert media_backfill.claim_media_backfill(session, worker) == job_id
    assert media_backfill.execute_media_backfill(job_id, worker)
    db.expire_all()
    job = db.get(MediaBackfill, job_id)
    assert job.status == "completed"
    assert job.checkpoint_message_id == message_id
    assert job.status_counts == {"decode_failed": 1}
    assert _original_status(db, message_id) == "decode_failed"
    assert len(attempts) == 1


@pytest.mark.parametrize("interruption", ["paused", "whitelist", "expired"])
def test_mobile_backfill_rechecks_permission_before_publish(db, monkeypatch, mobile_image_queue, interruption):
    from wechat_mobile_office_archive.mobile_office import media

    message_id, subscribe = mobile_image_queue
    channel_id = subscribe()
    job_id = _new_media_job(channel_id)
    worker = "mobile-backfill-test"
    with session_scope() as session:
        assert media_backfill.claim_media_backfill(session, worker) == job_id

    def resolve(*args, **kwargs):
        assert not media_backfill.process_mobile_office_media_once()
        with session_scope() as session:
            if interruption == "whitelist":
                session.get(Channel, channel_id).whitelist_version += 1
                session.execute(delete(ChannelSource).where(ChannelSource.channel_id == channel_id))
            elif interruption == "paused":
                session.get(MediaBackfill, job_id).status = "paused"
            else:
                session.get(MediaBackfill, job_id).lease_expires_at = datetime.now(timezone.utc)
        return media.MobileOfficeMediaResult(DecodeResult("not_downloaded"), None)

    monkeypatch.setattr(media, "resolve_mobile_office_image", resolve)
    assert not media_backfill.execute_media_backfill(job_id, worker)
    assert _original_status(db, message_id) is None
    assert db.get(MediaBackfill, job_id).checkpoint_message_id is None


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
