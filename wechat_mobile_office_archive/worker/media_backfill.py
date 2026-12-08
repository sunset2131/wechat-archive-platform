"""Claim and execute resumable, globally serialized media backfills."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, select, update

from ..archive.media import process_message_image
from ..db.models import (
    Account,
    Channel,
    ChannelSource,
    Conversation,
    MediaBackfill,
    Message,
    MessageMedia,
)
from ..db.session import session_scope
from ..logging import get_logger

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


def execute_media_backfill(job_id: int, worker_id: str, stopping=None) -> None:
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
