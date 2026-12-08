from __future__ import annotations

import uuid
from datetime import datetime, timezone

from wechat_mobile_office_archive.db.models import Account, Channel, ChannelRun, NotificationEvent, NotificationSettings
from wechat_mobile_office_archive.services.notifications import notify_failure


def _setup(db, *, enabled=True, smtp=False):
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
        consecutive_failures=1,
    )
    db.add(channel)
    db.flush()
    run = ChannelRun(
        channel_id=channel.id,
        trigger_type="schedule",
        status="failed",
        whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    db.flush()
    settings = db.get(NotificationSettings, 1)
    settings.enabled = enabled
    settings.failure_threshold = 1
    settings.cooldown_minutes = 1
    settings.notify_on = ["failed", "partial"]
    settings.recipients = "a@example.com" if smtp else ""
    settings.from_address = "from@example.com" if smtp else ""
    settings.smtp_host = "smtp.example.com" if smtp else ""
    db.flush()
    return channel, run


def test_disabled_notifications_do_nothing(db):
    channel, run = _setup(db, enabled=False)
    assert notify_failure(db, channel, run, "boom") is None


def test_missing_smtp_creates_skipped_event(db):
    channel, run = _setup(db, enabled=True, smtp=False)
    event = notify_failure(db, channel, run, "boom")
    db.flush()
    assert event is not None
    assert event.status == "skipped"
    assert channel.last_notified_at is not None
    count = db.query(NotificationEvent).count()
    assert count >= 1


def test_cooldown_blocks_duplicate(db):
    channel, run = _setup(db, enabled=True, smtp=False)
    first = notify_failure(db, channel, run, "boom")
    db.flush()
    second = notify_failure(db, channel, run, "boom")
    assert first is not None
    assert second is None
