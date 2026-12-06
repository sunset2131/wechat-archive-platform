from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from wechat_archive.archive.service import CollectionStats
from wechat_archive.db.models import Account, Channel, ChannelRun
from wechat_archive.worker.scheduler import (
    RunOutcome,
    _in_window,
    claim_run,
    compute_next_run,
    finish_run,
)


def test_weekday_schedule_without_hour_limits():
    channel = SimpleNamespace(
        enabled=True, weekdays=[2], timezone="Asia/Shanghai",
        window_start=None, window_end=None, interval_minutes=15,
    )
    monday = datetime(2026, 12, 7, 10, tzinfo=ZoneInfo(channel.timezone))
    tuesday_midnight = datetime(2026, 12, 8, tzinfo=ZoneInfo(channel.timezone))
    assert not _in_window(channel, monday)
    assert compute_next_run(channel, monday) == tuesday_midnight


def _channel(db, *, due=True, enabled=True):
    suffix = uuid.uuid4().hex[:8]
    account = Account(wxid=f"wxid_{suffix}", display_name="Test")
    db.add(account)
    db.flush()
    now = datetime.now(timezone.utc)
    channel = Channel(
        name=f"Channel {suffix}",
        slug=f"channel-{suffix}",
        account_id=account.id,
        enabled=enabled,
        interval_minutes=10,
        next_run_at=now - timedelta(minutes=1) if due else now + timedelta(hours=1),
        whitelist_version=1,
    )
    db.add(channel)
    db.flush()
    # Keep other channels from earlier tests from winning the claim.
    db.execute(
        update(Channel)
        .where(Channel.id != channel.id, Channel.next_run_at.is_not(None))
        .values(next_run_at=now + timedelta(days=1))
    )
    db.execute(
        update(ChannelRun)
        .where(ChannelRun.channel_id != channel.id, ChannelRun.status == "pending")
        .values(status="cancelled")
    )
    db.flush()
    return account, channel


def test_claim_due_channel_and_finish(db):
    account, channel = _channel(db)
    now = datetime.now(timezone.utc)
    run = claim_run(db, "worker-1", now)
    db.flush()
    assert run is not None
    assert run.channel_id == channel.id
    assert run.status == "running"
    assert run.lease_owner == "worker-1"
    assert channel.next_run_at > now

    stats = CollectionStats(conversations=1, seen=5, inserted=2)
    finish_run(db, run, RunOutcome("success", stats), now + timedelta(seconds=3))
    db.flush()
    db.refresh(channel)
    assert run.status == "success"
    assert run.duration_ms == 3000
    assert channel.last_status == "success"
    assert channel.last_seen == 5
    assert channel.consecutive_failures == 0


def test_failure_increments_consecutive_failures(db):
    account, channel = _channel(db)
    now = datetime.now(timezone.utc)
    run = claim_run(db, "worker-1", now)
    finish_run(db, run, RunOutcome("failed", CollectionStats(), "boom"), now)
    db.flush()
    db.refresh(channel)
    assert channel.consecutive_failures == 1
    assert channel.last_status == "failed"
    assert channel.last_error == "boom"


def test_manual_pending_run_is_claimed(db):
    account, channel = _channel(db, due=False)
    run = ChannelRun(
        channel_id=channel.id,
        trigger_type="manual",
        status="pending",
        whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    db.flush()
    claimed = claim_run(db, "worker-1", datetime.now(timezone.utc))
    assert claimed.id == run.id
    assert claimed.status == "running"


def test_second_worker_cannot_claim_same_channel(db):
    account, channel = _channel(db)
    now = datetime.now(timezone.utc)
    first = claim_run(db, "worker-1", now)
    second = claim_run(db, "worker-2", now)
    assert first is not None
    assert second is None


def test_lease_generation_mismatch_rejects_finish(db):
    account, channel = _channel(db)
    now = datetime.now(timezone.utc)
    run = claim_run(db, "worker-1", now)
    run.lease_generation = 99
    db.flush()
    from wechat_archive.worker.scheduler import CollectionStats, RunOutcome

    with __import__("pytest").raises(RuntimeError):
        finish_run(
            db,
            run,
            RunOutcome("success", CollectionStats()),
            now,
            worker_id="worker-1",
            lease_generation=1,
        )


def test_expired_lease_cannot_finish(db):
    account, channel = _channel(db)
    now = datetime.now(timezone.utc)
    run = claim_run(db, "worker-1", now)
    run.lease_expires_at = now - timedelta(seconds=1)
    db.flush()
    from wechat_archive.worker.scheduler import CollectionStats, RunOutcome

    with __import__("pytest").raises(RuntimeError):
        finish_run(
            db,
            run,
            RunOutcome("success", CollectionStats()),
            now,
            worker_id="worker-1",
            lease_generation=run.lease_generation,
        )


def test_compute_next_run_stays_in_window(db):
    account, channel = _channel(db, due=False)
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    channel.window_start = datetime(2026, 12, 6, 8, 0).time()
    channel.window_end = datetime(2026, 12, 6, 18, 0).time()
    channel.interval_minutes = 30
    next_run = compute_next_run(channel, now, now)
    assert next_run is not None
    assert next_run > now
