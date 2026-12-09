"""Claim and execute resumable, globally serialized media backfills."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, select, update

from ..archive.media import process_message_image
from ..config import get_settings
from ..db.models import (
    Account,
    Channel,
    ChannelSource,
    Conversation,
    MediaBackfill,
    Message,
    MessageMedia,
    MessageRaw,
)
from ..db.session import session_scope, try_advisory_session
from ..logging import get_logger
from ..mobile_office.reader import MobileOfficeReadError
from ..services.mobile_office_accounts import reader_for_platform

logger = get_logger(__name__)
BATCH_SIZE = 10
LEASE = timedelta(seconds=120)


def claim_media_backfill(db, worker_id: str, now: datetime | None = None) -> int | None:
    now = now or datetime.now(timezone.utc)
    job = db.scalar(
        select(MediaBackfill)
        .where(
            (MediaBackfill.status == "pending")
            | (
                (MediaBackfill.status == "running")
                & (MediaBackfill.lease_expires_at < now)
            )
        )
        .order_by(MediaBackfill.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    if job.started_at is None:
        job.started_at = now
    job.status = "running"
    job.worker_id = worker_id
    job.lease_expires_at = now + LEASE
    job.paused_at = None
    db.flush()
    return job.id


def _unfinished_media_exists(retry_failed: bool):
    original = exists(
        select(MessageMedia.id).where(
            MessageMedia.message_id == Message.id,
            MessageMedia.variant == "original",
        )
    )
    retryable_original = exists(
        select(MessageMedia.id).where(
            MessageMedia.message_id == Message.id,
            MessageMedia.variant == "original",
            MessageMedia.status.in_(
                (
                    "thumbnail_only",
                    "not_downloaded",
                    "needs_image_key",
                    "needs_ffmpeg",
                    "decode_failed",
                    "unsupported_format",
                )
            ),
        )
    )
    return (~original | retryable_original) if retry_failed else ~original


def _target_query(channel_id: int, retry_failed: bool):
    return (
        select(Message, Conversation.username, Account)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(Account, Account.id == Message.account_id)
        .where(
            ChannelSource.channel_id == channel_id,
            Message.base_type == 3,
            _unfinished_media_exists(retry_failed),
        )
    )


def _finish(job_id: int, worker_id: str, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        job = db.get(MediaBackfill, job_id)
        if job is None or job.status != "running" or job.worker_id != worker_id:
            return
        job.status = status
        job.error = error
        job.worker_id = None
        job.lease_expires_at = None
        job.finished_at = datetime.now(timezone.utc)


def _execute_wechat_backfill(job_id: int, worker_id: str, stopping=None) -> None:
    try:
        with session_scope() as db:
            job = db.get(MediaBackfill, job_id)
            if job is None or job.status != "running" or job.worker_id != worker_id:
                return
            target = _target_query(job.channel_id, job.retry_failed)
            job.total_messages = int(db.scalar(select(func.count()).select_from(target.subquery())) or 0)
            channel_id = job.channel_id
            retry_failed = job.retry_failed
            expected_whitelist_version = job.whitelist_version
            checkpoint = job.checkpoint_message_id or 0
            db.commit()

        while stopping is None or not stopping.is_set():
            with session_scope() as db:
                job = db.get(MediaBackfill, job_id)
                if job is None or job.status != "running" or job.worker_id != worker_id:
                    return
                channel = db.get(Channel, channel_id)
                if channel is None or channel.whitelist_version != expected_whitelist_version:
                    _finish(job_id, worker_id, "failed", "通道白名单已变更，请重新启动回填")
                    return
                rows = db.execute(
                    _target_query(channel_id, retry_failed)
                    .where(Message.id > checkpoint)
                    .order_by(Message.id)
                    .limit(BATCH_SIZE)
                ).all()
                if not rows:
                    _finish(job_id, worker_id, "completed")
                    return

                for message, conversation_username, account in rows:
                    job = db.get(MediaBackfill, job_id, populate_existing=True)
                    if job is None or job.status != "running" or job.worker_id != worker_id:
                        return
                    channel = db.get(Channel, channel_id, populate_existing=True)
                    if channel is None or channel.whitelist_version != expected_whitelist_version:
                        _finish(job_id, worker_id, "failed", "通道白名单已变更，请重新启动回填")
                        return
                    try:
                        counts = process_message_image(
                            db, account, message, conversation_username
                        )
                    except Exception as exc:
                        logger.exception("消息 %s 的图片回填失败", message.id)
                        counts = {"decode_failed": 1}
                        logger.debug("图片回填异常类型：%s", type(exc).__name__)
                    status_counts = dict(job.status_counts or {})
                    for status, amount in counts.items():
                        status_counts[status] = int(status_counts.get(status, 0)) + amount
                    job.status_counts = status_counts
                    job.processed_messages += 1
                    job.checkpoint_message_id = message.id
                    job.lease_expires_at = datetime.now(timezone.utc) + LEASE
                    checkpoint = message.id
                    db.commit()
    except Exception as exc:
        logger.exception("图片回填任务 %s 执行失败", job_id)
        _finish(job_id, worker_id, "failed", f"图片回填执行失败：{type(exc).__name__}")


def _automatic_channel():
    paused = exists(select(MediaBackfill.id).where(
        MediaBackfill.channel_id == Channel.id, MediaBackfill.status == "paused"
    ))
    return Channel.enabled.is_(True) & ~paused


def _member_channels(message_id: int):
    return (
        select(Channel.id)
        .join(ChannelSource, ChannelSource.channel_id == Channel.id)
        .join(Message, (Message.account_id == ChannelSource.account_id)
              & (Message.conversation_id == ChannelSource.conversation_id))
        .where(Message.id == message_id, Channel.account_id == Message.account_id)
        .order_by(Channel.id)
    )


def _can_backfill(db, message_id: int, job: MediaBackfill | None, *, lock: bool = False) -> bool:
    members = _member_channels(message_id)
    if job is not None:
        members = members.where(Channel.id == job.channel_id)
    if lock:
        # Channel edits and backfill pause take the same channel lock. Recheck the
        # membership and pause status in a fresh PostgreSQL statement afterwards.
        locked = db.scalars(members.with_for_update(of=Channel)).all()
        if not locked:
            return False
        members = members.where(Channel.id.in_(locked))
    if job is None:
        members = members.where(_automatic_channel())
    return db.scalar(members.limit(1)) is not None


def _has_lease(job: MediaBackfill | None, claim: MediaBackfill) -> bool:
    return (
        job is not None
        and job.status == "running"
        and job.worker_id == claim.worker_id
        and job.lease_expires_at == claim.lease_expires_at
        and job.lease_expires_at is not None
        and job.lease_expires_at > datetime.now(timezone.utc)
    )


def _release(job: MediaBackfill, status: str, error: str | None = None) -> None:
    job.status = status
    job.worker_id = None
    job.lease_expires_at = None
    job.error = error
    if status in {"failed", "completed"}:
        job.finished_at = datetime.now(timezone.utc)


def _check_job(db, claim: MediaBackfill, *, lock: bool = False) -> MediaBackfill | None:
    channel = db.get(Channel, claim.channel_id, with_for_update=lock, populate_existing=True)
    job = db.get(MediaBackfill, claim.id, with_for_update=lock, populate_existing=True)
    if not _has_lease(job, claim):
        return None
    if channel is None or channel.whitelist_version != claim.whitelist_version:
        if lock:
            _release(job, "failed", "通道白名单已变更，请重新启动回填")
        return None
    return job


def _finish_mobile_attempt(db, job: MediaBackfill, message_id: int, counts: dict[str, int]) -> None:
    status_counts = dict(job.status_counts or {})
    for status, amount in counts.items():
        status_counts[status] = status_counts.get(status, 0) + amount
    job.status_counts = status_counts
    job.processed_messages += 1
    job.total_messages = max(job.total_messages, job.processed_messages)
    job.checkpoint_message_id = message_id
    remaining = _target_query(job.channel_id, job.retry_failed).where(Message.id > message_id)
    _release(job, "pending" if db.scalar(select(exists(remaining))) else "completed")


def _mobile_account_dir(source_identity: str):
    try:
        return next((account.account_dir for account in reader_for_platform().list_accounts()
                     if account.account_id == source_identity), None)
    except (MobileOfficeReadError, OSError):
        return None


def _process_mobile_attempt(message_id: int, claim: MediaBackfill | None, stopping) -> bool:
    from ..archive.media import save_mobile_office_image
    from ..mobile_office.media import parse_image_reference, resolve_mobile_office_image

    with try_advisory_session(f"mobile-office-image:{message_id}") as (db, acquired):
        if not acquired:
            return False
        if claim is not None and _check_job(db, claim) is None:
            return False
        if not _can_backfill(db, message_id, claim):
            return False
        row = db.execute(
            select(Account.source_identity, MessageRaw.content_raw, MessageRaw.content_encoding)
            .select_from(Message)
            .join(Account, Account.id == Message.account_id)
            .outerjoin(MessageRaw, MessageRaw.message_id == Message.id)
            .where(Message.id == message_id, Message.base_type == 3,
                   Account.source_type == "mobile_office")
        ).one_or_none()
        if row is None:
            return False
        attempted = db.scalar(select(MessageMedia.status).where(
            MessageMedia.message_id == message_id, MessageMedia.variant == "original"
        ))
        if claim is None and attempted is not None:
            return False
        skip_fetch = attempted is not None and (
            attempted in {"available", "too_large"} or not claim.retry_failed
        )
        db.commit()

        result = None
        if not skip_fetch and (stopping is None or not stopping.is_set()):
            reference = parse_image_reference(row.content_raw or "", row.content_encoding or "text")
            account_dir = _mobile_account_dir(row.source_identity) if reference is not None else None
            if not _can_backfill(db, message_id, claim):
                return False
            if claim is not None and _check_job(db, claim) is None:
                return False
            db.commit()
            result = resolve_mobile_office_image(
                reference, account_dir, max_bytes=get_settings().max_image_bytes, stopping=stopping
            )

        if stopping is not None and stopping.is_set():
            return False
        # The collector also takes the message lock before validating channels.
        message = db.get(Message, message_id, with_for_update=True)
        if message is None or message.base_type != 3:
            return False
        if not skip_fetch:
            raw = db.get(MessageRaw, message_id)
            latest = (raw.content_raw, raw.content_encoding) if raw is not None else (None, None)
            if latest != (row.content_raw, row.content_encoding):
                return False
        if claim is not None and (job := _check_job(db, claim, lock=True)) is None:
            return False
        if not _can_backfill(db, message_id, claim, lock=claim is None):
            return False
        counts = {attempted: 1} if skip_fetch else save_mobile_office_image(db, message, result)
        if claim is not None:
            _finish_mobile_attempt(db, job, message_id, counts)
        return True


def process_mobile_office_media_once(stopping=None) -> bool:
    if stopping is not None and stopping.is_set():
        return False
    with session_scope() as db:
        eligible = exists(
            select(ChannelSource.channel_id)
            .join(Channel, Channel.id == ChannelSource.channel_id)
            .where(ChannelSource.account_id == Message.account_id,
                   ChannelSource.conversation_id == Message.conversation_id,
                   Channel.account_id == Message.account_id, _automatic_channel())
        )
        message_id = db.scalar(
            select(Message.id).join(Account, Account.id == Message.account_id)
            .where(Account.source_type == "mobile_office", Message.base_type == 3,
                   eligible, _unfinished_media_exists(False))
            .order_by(Message.id).limit(1)
        )
    if message_id is None:
        return False
    try:
        return _process_mobile_attempt(message_id, None, stopping)
    except Exception as exc:
        logger.warning("中移办公自动补图失败，消息 %s，异常类型 %s", message_id, type(exc).__name__)
        return False


def _execute_mobile_backfill(claim: MediaBackfill, stopping) -> bool:
    try:
        with session_scope() as db:
            job = _check_job(db, claim, lock=True)
            if job is None:
                return False
            target = _target_query(job.channel_id, job.retry_failed).where(
                Message.id > (job.checkpoint_message_id or 0)
            )
            message_id = db.scalar(target.with_only_columns(Message.id).order_by(Message.id).limit(1))
            if message_id is None:
                _release(job, "completed")
                return True
            if job.total_messages == 0:
                job.total_messages = int(db.scalar(select(func.count()).select_from(target.subquery())) or 0)
        if _process_mobile_attempt(message_id, claim, stopping):
            return True
        with session_scope() as db:
            job = _check_job(db, claim, lock=True)
            if job is not None:
                _release(job, "pending")
        return False
    except Exception as exc:
        logger.warning("中移办公图片回填任务 %s 失败，异常类型 %s", claim.id, type(exc).__name__)
        with session_scope() as db:
            job = _check_job(db, claim, lock=True)
            if job is not None:
                _release(job, "failed", "图片回填未能提交，请重试")
        return False


def execute_media_backfill(job_id: int, worker_id: str, stopping=None) -> bool:
    with session_scope() as db:
        claim = db.get(MediaBackfill, job_id)
        if claim is None or claim.status != "running" or claim.worker_id != worker_id:
            return False
        source_type = db.scalar(select(Account.source_type).join(Channel, Channel.account_id == Account.id)
                                .where(Channel.id == claim.channel_id))
    if source_type == "mobile_office":
        return _execute_mobile_backfill(claim, stopping)
    _execute_wechat_backfill(job_id, worker_id, stopping)
    return True
