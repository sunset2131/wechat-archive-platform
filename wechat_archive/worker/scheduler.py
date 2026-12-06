"""Database-backed channel scheduler and run lifecycle."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select, text
from sqlalchemy.orm import Session

from ..archive.service import CollectionStats
from ..db.models import Channel, ChannelRun, ChannelSource, Message, RunLog

MAX_BATCH_CHANNELS = 8
WHITELIST_CHANGED = "采集期间通道白名单发生变化"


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
    local = moment.astimezone(_channel_tz(channel))
    current = local.time()
    start = channel.window_start or time.min
    end = channel.window_end or time.max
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
    tz = _channel_tz(channel)
    local = moment.astimezone(tz)
    allowed = set(channel.weekdays) if channel.weekdays else set(range(1, 8))
    for day_offset in range(0, 8):
        day = local.date() + timedelta(days=day_offset)
        if day.isoweekday() not in allowed:
            continue
        candidate = datetime.combine(day, channel.window_start or time.min, tzinfo=tz)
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


def _account_running():
    other_channel = Channel.__table__.alias()
    active_run = ChannelRun.__table__.alias()
    return exists(
        select(1)
        .select_from(other_channel.join(active_run, other_channel.c.id == active_run.c.channel_id))
        .where(other_channel.c.account_id == Channel.account_id, active_run.c.status == "running")
    )


def claim_runs(
    db: Session, worker_id: str, now: datetime | None = None, *, limit: int = MAX_BATCH_CHANNELS
) -> list[ChannelRun]:
    # Serialize selection across workers. The transaction ends before any snapshot I/O.
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(hashtextextended('wechat:claim-runs', 0))")):
        return []
    now = now or datetime.now(timezone.utc)
    lease_until = now + timedelta(seconds=120)
    initialize_channels(db, now)
    manual_query = (
        select(Channel, ChannelRun.id)
        .join(ChannelRun, ChannelRun.channel_id == Channel.id)
        .where(ChannelRun.status == "pending", ~_account_running())
        .order_by(ChannelRun.id)
        .with_for_update(of=Channel, skip_locked=True)
        .limit(1)
    )
    manual_candidate = db.execute(manual_query).first()
    if manual_candidate is not None:
        _, run_id = manual_candidate
        manual = db.get(ChannelRun, run_id, populate_existing=True, with_for_update=True)
        if manual is not None and manual.status == "pending":
            manual.status = "running"
            manual.started_at = now
            manual.lease_owner = worker_id
            manual.lease_expires_at = lease_until
            manual.lease_generation = (manual.lease_generation or 0) + 1
            db.flush()
            return [manual]

    due_query = (
        select(Channel).where(
            Channel.enabled.is_(True), Channel.next_run_at <= now,
            ~_busy_run_exists(), ~_account_running(),
        )
        .order_by(Channel.next_run_at, Channel.id)
        .with_for_update(skip_locked=True)
        .limit(1)
        .execution_options(populate_existing=True)
    )
    selected = []
    while len(selected) < limit:
        channel = db.scalar(due_query)
        if channel is None:
            break
        if not _in_window(channel, now):
            channel.next_run_at = _next_window_start(channel, now)
        else:
            # Recheck after taking the channel lock in case a manual request committed
            # after the due query started.
            active = db.scalar(
                select(exists().where(
                    ChannelRun.channel_id == channel.id,
                    ChannelRun.status.in_(("pending", "running")),
                ))
            )
            if not active:
                selected.append((channel, channel.next_run_at))
                channel.last_run_at = now
                channel.next_run_at = compute_next_run(channel, now, now)
                if len(selected) == 1:
                    due_query = due_query.where(Channel.account_id == channel.account_id)
        db.flush()

    batch_id = uuid4().hex if len(selected) > 1 else None
    runs = [
        ChannelRun(
            channel_id=channel.id,
            trigger_type="schedule",
            status="running",
            started_at=now,
            scheduled_for=scheduled_for,
            collection_batch_id=batch_id,
            collection_batch_size=len(selected) if batch_id else None,
            lease_owner=worker_id,
            lease_expires_at=lease_until,
            lease_generation=1,
            whitelist_version=channel.whitelist_version,
        )
        for channel, scheduled_for in selected
    ]
    db.add_all(runs)
    db.flush()
    return runs


def claim_run(db: Session, worker_id: str, now: datetime | None = None) -> ChannelRun | None:
    runs = claim_runs(db, worker_id, now, limit=1)
    return runs[0] if runs else None


def reclaim_expired_runs(db: Session, now: datetime | None = None) -> int:
    from ..services.notifications import notify_failure

    now = now or datetime.now(timezone.utc)
    expired = db.execute(
        select(ChannelRun.id, ChannelRun.channel_id)
        .where(
            ChannelRun.status == "running",
            ChannelRun.lease_expires_at.is_not(None),
            ChannelRun.lease_expires_at < now,
        )
        .order_by(ChannelRun.channel_id)
    ).all()
    reclaimed = 0
    for run_id, channel_id in expired:
        channel = db.scalar(
            select(Channel).where(Channel.id == channel_id).with_for_update(skip_locked=True)
        )
        if channel is None:
            continue
        run = db.scalar(
            select(ChannelRun)
            .where(ChannelRun.id == run_id, ChannelRun.status == "running", ChannelRun.lease_expires_at < now)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if run is None:
            continue
        reclaimed += 1
        run.status = "failed"
        run.finished_at = now
        run.error = "工作进程租约已过期"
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
    return reclaimed


def finish_run(
    db: Session,
    run: ChannelRun,
    outcome: RunOutcome,
    now: datetime | None = None,
    *,
    worker_id: str | None = None,
    lease_generation: int | None = None,
) -> None:
    channel = db.get(Channel, run.channel_id, populate_existing=True, with_for_update=True)
    if channel is None:
        return
    run = db.scalar(
        select(ChannelRun)
        .where(ChannelRun.id == run.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if run is None:
        return
    if worker_id is not None and run.lease_owner != worker_id:
        raise RuntimeError("采集任务租约所属进程已变化")
    if lease_generation is not None and run.lease_generation != lease_generation:
        raise RuntimeError("采集任务租约版本已变化")
    if run.status != "running":
        raise RuntimeError("采集任务当前未运行")
    db_now = db.scalar(text("SELECT clock_timestamp()"))
    if run.lease_expires_at is None or run.lease_expires_at <= db_now:
        raise RuntimeError("采集任务租约已过期")
    now = now or db_now

    status = outcome.status
    error = outcome.error
    if channel.whitelist_version != run.whitelist_version:
        status = "partial" if status == "success" else status
        if WHITELIST_CHANGED not in (error or ""):
            error = (error + "；" if error else "") + WHITELIST_CHANGED

    run.status = status
    run.finished_at = now
    if run.started_at is not None:
        run.duration_ms = int((now - run.started_at).total_seconds() * 1000)
    run.conversations_total = outcome.stats.conversations
    run.messages_seen = max(run.messages_seen, outcome.stats.seen)
    run.messages_inserted = max(run.messages_inserted, outcome.stats.inserted)
    run.messages_skipped = run.messages_seen - run.messages_inserted
    run.messages_in_scope = outcome.messages_in_scope
    run.error = error
    run.lease_owner = None
    run.lease_expires_at = None

    channel.last_run_at = now
    channel.last_status = status
    channel.last_seen = run.messages_seen
    channel.last_inserted = run.messages_inserted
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
