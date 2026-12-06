"""Database-backed channel scheduler and run lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select, text
from sqlalchemy.orm import Session

from ..archive.service import CollectionStats
from ..db.models import Channel, ChannelRun, ChannelSource, Message, RunLog


@dataclass
class RunOutcome:
    status: str
    stats: CollectionStats
    error: str | None = None
    messages_in_scope: int = 0


def _channel_tz(channel: Channel) -> ZoneInfo:
    try:
        return ZoneInfo(channel.timezone or "Asia/Shanghai")
    except Exception:
        return ZoneInfo("Asia/Shanghai")


def _in_window(channel: Channel, moment: datetime) -> bool:
    if channel.window_start is None or channel.window_end is None:
        return True
    local = moment.astimezone(_channel_tz(channel))
    current = local.time()
    start, end = channel.window_start, channel.window_end
    if start <= end:
        weekday = local.isoweekday()
        inside = start <= current <= end
    else:
        # 22:00-06:00 belongs to the day the window started.
        weekday = (
            (local - timedelta(days=1)).isoweekday()
            if current <= end
            else local.isoweekday()
        )
        inside = current >= start or current <= end
    if channel.weekdays and weekday not in set(channel.weekdays):
        return False
    return inside


def _next_window_start(channel: Channel, moment: datetime) -> datetime:
    if channel.window_start is None:
        return moment
    tz = _channel_tz(channel)
    local = moment.astimezone(tz)
    allowed = set(channel.weekdays) if channel.weekdays else set(range(1, 8))
    for day_offset in range(0, 8):
        day = local.date() + timedelta(days=day_offset)
        if day.isoweekday() not in allowed:
            continue
        candidate = datetime.combine(day, channel.window_start, tzinfo=tz)
        if candidate > local:
            return candidate.astimezone(timezone.utc)
    return moment


def compute_next_run(
    channel: Channel,
    now: datetime,
    last_run_at: datetime | None = None,
) -> datetime | None:
    if not channel.enabled:
        return None
    if not _in_window(channel, now):
        return _next_window_start(channel, now)
    base = last_run_at or now
    candidate = base + timedelta(minutes=max(1, channel.interval_minutes))
    if candidate < now:
        candidate = now + timedelta(minutes=max(1, channel.interval_minutes))
    if not _in_window(channel, candidate):
        candidate = _next_window_start(channel, candidate)
    return candidate.astimezone(timezone.utc)


def initialize_channels(db: Session, now: datetime) -> None:
    for channel in db.scalars(
        select(Channel).where(
            Channel.enabled.is_(True), Channel.next_run_at.is_(None)
        )
    ):
        channel.next_run_at = compute_next_run(channel, now)
    db.flush()


def _busy_run_exists():
    return exists().where(
        ChannelRun.channel_id == Channel.id,
        ChannelRun.status.in_(("pending", "running")),
    )


def claim_run(db: Session, worker_id: str, now: datetime | None = None) -> ChannelRun | None:
    now = now or datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=120)
    initialize_channels(db, now)

    manual = db.scalar(
        select(ChannelRun)
        .where(ChannelRun.status == "pending")
        .order_by(ChannelRun.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if manual is not None:
        manual.status = "running"
        manual.started_at = now
        manual.lease_owner = worker_id
        manual.lease_expires_at = lease_until
        manual.lease_generation = (manual.lease_generation or 0) + 1
        db.flush()
        return manual

    channel = db.scalar(
        select(Channel)
        .where(
            Channel.enabled.is_(True),
            Channel.next_run_at.is_not(None),
            Channel.next_run_at <= now,
            ~_busy_run_exists(),
        )
        .order_by(Channel.next_run_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if channel is None:
        return None
    if not _in_window(channel, now):
        channel.next_run_at = _next_window_start(channel, now)
        db.flush()
        return None

    run = ChannelRun(
        channel_id=channel.id,
        trigger_type="schedule",
        status="running",
        started_at=now,
        lease_owner=worker_id,
        lease_expires_at=lease_until,
        lease_generation=1,
        whitelist_version=channel.whitelist_version,
    )
    db.add(run)
    channel.last_run_at = now
    channel.next_run_at = compute_next_run(channel, now, now)
    db.flush()
    return run


def reclaim_expired_runs(db: Session, now: datetime | None = None) -> int:
    from ..services.notifications import notify_failure

    now = now or datetime.now(timezone.utc)
    expired = db.scalars(
        select(ChannelRun)
        .where(
            ChannelRun.status == "running",
            ChannelRun.lease_expires_at.is_not(None),
            ChannelRun.lease_expires_at < now,
        )
        .with_for_update(skip_locked=True)
    ).all()
    for run in expired:
        channel = db.scalar(
            select(Channel).where(Channel.id == run.channel_id).with_for_update()
        )
        run.status = "failed"
        run.finished_at = now
        run.error = "worker lease expired"
        run.lease_owner = None
        run.lease_expires_at = None
        run.lease_generation = (run.lease_generation or 0) + 1
        if channel is not None:
            channel.last_status = "failed"
            channel.last_error = run.error
            channel.consecutive_failures = (channel.consecutive_failures or 0) + 1
            run.messages_in_scope = int(
                db.scalar(
                    select(func.count())
                    .select_from(Message)
                    .join(
                        ChannelSource,
                        (ChannelSource.conversation_id == Message.conversation_id)
                        & (ChannelSource.account_id == Message.account_id),
                    )
                    .where(ChannelSource.channel_id == channel.id)
                )
                or 0
            )
            if channel.enabled and run.trigger_type != "manual":
                channel.next_run_at = compute_next_run(channel, now, now)
            db.add(
                RunLog(
                    run_id=run.id,
                    level="ERROR",
                    message=run.error,
                    context={},
                )
            )
            run.log_count = (run.log_count or 0) + 1
            notify_failure(db, channel, run, run.error, now)
    db.flush()
    return len(expired)


def finish_run(
    db: Session,
    run: ChannelRun,
    outcome: RunOutcome,
    now: datetime | None = None,
    *,
    worker_id: str | None = None,
    lease_generation: int | None = None,
) -> None:
    db_now = db.execute(text("SELECT clock_timestamp()")).scalar()
    now = now or db_now
    run = db.scalar(
        select(ChannelRun)
        .where(ChannelRun.id == run.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if run is None:
        return
    if worker_id is not None and run.lease_owner != worker_id:
        raise RuntimeError("run lease owner changed")
    if lease_generation is not None and run.lease_generation != lease_generation:
        raise RuntimeError("run lease generation changed")
    if run.status != "running":
        raise RuntimeError("run is not running")
    if run.lease_expires_at is None or run.lease_expires_at <= db_now:
        raise RuntimeError("run lease expired")
    channel = db.scalar(
        select(Channel)
        .where(Channel.id == run.channel_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if channel is None:
        return

    status = outcome.status
    error = outcome.error
    if channel.whitelist_version != run.whitelist_version:
        status = "partial" if status == "success" else status
        error = (error + "; " if error else "") + "whitelist changed during run"

    run.status = status
    run.finished_at = now
    if run.started_at is not None:
        run.duration_ms = int((now - run.started_at).total_seconds() * 1000)
    run.conversations_total = outcome.stats.conversations
    run.messages_seen = outcome.stats.seen
    run.messages_inserted = outcome.stats.inserted
    run.messages_skipped = max(0, outcome.stats.seen - outcome.stats.inserted)
    run.messages_in_scope = outcome.messages_in_scope
    run.error = error
    run.lease_owner = None
    run.lease_expires_at = None

    channel.last_run_at = now
    channel.last_status = status
    channel.last_seen = outcome.stats.seen
    channel.last_inserted = outcome.stats.inserted
    channel.last_error = error
    if status in ("failed", "partial"):
        channel.consecutive_failures = (channel.consecutive_failures or 0) + 1
    else:
        channel.consecutive_failures = 0
    if channel.enabled:
        if run.trigger_type == "manual" and channel.next_run_at is not None:
            pass
        else:
            channel.next_run_at = compute_next_run(channel, now, now)
    else:
        channel.next_run_at = None
    db.flush()
