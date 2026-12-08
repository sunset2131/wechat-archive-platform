"""Claim and execute panel-triggered image warm-up jobs.

Only the non-UI modes run here: ``sweep`` (one full local decode pass) and
``watch`` (poll new local files for N minutes while the operator opens images in
WeChat). The keyboard-only viewer walk stays a local CLI action because it needs
a foreground WeChat window that a background worker must not fight for.
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, select, update

from ..archive.media import _account_config_path
from ..db.models import Account, Channel, ChannelSource, Conversation, MediaWarmupJob
from ..db.session import session_scope, try_advisory_session
from ..logging import get_logger
from ..media_warmup.harvest import ensure_xor_key
from ..media_warmup.plan import WarmupTarget, build_plan
from ..media_warmup.sweep import OwnershipLost, sweep_missing

logger = get_logger(__name__)
LEASE = timedelta(seconds=300)
WATCH_INTERVAL = 5.0


def claim_media_warmup(db, worker_id: str, now: datetime | None = None) -> int | None:
    now = now or datetime.now(timezone.utc)
    job = db.scalar(
        select(MediaWarmupJob)
        .where(
            (
                (MediaWarmupJob.status == "pending")
                & (
                    MediaWarmupJob.next_pass_at.is_(None)
                    | (MediaWarmupJob.next_pass_at <= now)
                )
            )
            | (
                (MediaWarmupJob.status == "running")
                & (MediaWarmupJob.lease_expires_at < now)
            )
        )
        .order_by(MediaWarmupJob.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    job.status = "running"
    job.started_at = job.started_at or now
    job.worker_id = worker_id
    job.next_pass_at = None
    job.lease_expires_at = now + LEASE
    db.flush()
    return job.id


def _finish(job_id: int, worker_id: str, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        db.execute(
            update(MediaWarmupJob)
            .where(
                MediaWarmupJob.id == job_id,
                MediaWarmupJob.worker_id == worker_id,
                MediaWarmupJob.status == "running",
            )
            .values(
                status=status,
                error=error,
                worker_id=None,
                lease_expires_at=None,
                next_pass_at=None,
                finished_at=datetime.now(timezone.utc),
            )
        )


def _group_by_account(targets: list[WarmupTarget]) -> dict[str, list[WarmupTarget]]:
    grouped: dict[str, list[WarmupTarget]] = {}
    for target in targets:
        grouped.setdefault(target.account_wxid, []).append(target)
    return grouped


def _should_stop(job_id: int, worker_id: str, stopping) -> bool:
    if stopping is not None and stopping.is_set():
        return True
    with session_scope() as db:
        job = db.get(MediaWarmupJob, job_id)
        return (
            job is None
            or job.status != "running"
            or job.stop_requested
            or job.worker_id != worker_id
        )


def _renew(job_id: int, worker_id: str) -> bool:
    """Extend the lease only while this worker still owns the running job."""
    with session_scope() as db:
        changed = db.execute(
            update(MediaWarmupJob)
            .where(
                MediaWarmupJob.id == job_id,
                MediaWarmupJob.worker_id == worker_id,
                MediaWarmupJob.status == "running",
                MediaWarmupJob.stop_requested.is_(False),
            )
            .values(lease_expires_at=datetime.now(timezone.utc) + LEASE)
        )
        return bool(changed.rowcount)


def execute_media_warmup(job_id: int, worker_id: str, stopping=None) -> None:
    try:
        with session_scope() as db:
            job = db.get(MediaWarmupJob, job_id)
            if job is None or job.status != "running" or job.worker_id != worker_id:
                return
            channel_id = job.channel_id
            mode = job.mode
            minutes = job.minutes
            started_at = job.started_at or datetime.now(timezone.utc)
            last_scan_at = job.last_scan_at
            channel = db.get(Channel, channel_id)
            if channel is None:
                _finish(job_id, worker_id, "failed", "通道不存在")
                return
            whitelist_version = channel.whitelist_version
            usernames = [
                username
                for (username,) in db.execute(
                    select(Conversation.username)
                    .join(ChannelSource, ChannelSource.conversation_id == Conversation.id)
                    .where(ChannelSource.channel_id == channel_id)
                )
            ]
        talker_hashes = {
            username: hashlib.md5(username.encode("utf-8")).hexdigest()
            for username in usernames
        }
        deadline = started_at + timedelta(minutes=minutes)

        while True:
            if _should_stop(job_id, worker_id, stopping):
                _finish(job_id, worker_id, "cancelled")
                return
            with session_scope() as db:
                channel = db.get(Channel, channel_id)
                if channel is None or channel.whitelist_version != whitelist_version:
                    _finish(job_id, worker_id, "failed", "通道白名单已变更，请重新开始")
                    return
                plan = build_plan(db, channel_id=channel_id)
                job = db.get(MediaWarmupJob, job_id)
                if job is None:
                    return
                updated = db.execute(
                    update(MediaWarmupJob)
                    .where(
                        MediaWarmupJob.id == job_id,
                        MediaWarmupJob.worker_id == worker_id,
                        MediaWarmupJob.status == "running",
                        MediaWarmupJob.stop_requested.is_(False),
                    )
                    .values(
                        pending_total=case(
                            (MediaWarmupJob.pending_total == 0, len(plan.targets)),
                            else_=MediaWarmupJob.pending_total,
                        ),
                        pending_remaining=len(plan.targets),
                        lease_expires_at=datetime.now(timezone.utc) + LEASE,
                    )
                )
                if not updated.rowcount:
                    raise OwnershipLost("task ownership lost or stop requested")
            if not plan.targets:
                _finish(job_id, worker_id, "completed")
                return

            scanned = decoded = matched = 0
            since = (
                last_scan_at.timestamp() - 5
                if mode == "watch" and last_scan_at is not None
                else None
            )
            pass_started_at = datetime.now(timezone.utc)
            for wxid, targets in _group_by_account(plan.targets).items():
                if _should_stop(job_id, worker_id, stopping):
                    _finish(job_id, worker_id, "cancelled")
                    return
                attempts = 1 if mode == "watch" else 6
                processed = False
                for attempt in range(attempts):
                    if _should_stop(job_id, worker_id, stopping):
                        _finish(job_id, worker_id, "cancelled")
                        return
                    with try_advisory_session(f"wechat-image-warmup:{wxid}") as (
                        session,
                        acquired,
                    ):
                        if acquired and session is not None:
                            processed = True
                            account = session.scalar(
                                select(Account).where(Account.wxid == wxid)
                            )
                            if account is None:
                                break
                            xor_key = ensure_xor_key(
                                session, account, _account_config_path(account)
                            )
                            by_conversation: dict[str, list[WarmupTarget]] = {}
                            for target in targets:
                                by_conversation.setdefault(
                                    target.conversation_username, []
                                ).append(target)
                            for username, conversation_targets in by_conversation.items():
                                if not _renew(job_id, worker_id):
                                    raise OwnershipLost("task ownership lost")
                                result = sweep_missing(
                                    session,
                                    account,
                                    conversation_targets,
                                    apply=True,
                                    xor_key=xor_key,
                                    since=since,
                                    talker_hash=talker_hashes.get(username),
                                    heartbeat=lambda: _renew(job_id, worker_id),
                                )
                                scanned += result.scanned_files
                                decoded += result.decoded_files
                                matched += result.matched_messages
                                if not _renew(job_id, worker_id):
                                    raise OwnershipLost("task ownership lost")
                            break
                    if attempt + 1 < attempts:
                        time.sleep(5)
                if not processed:
                    if mode == "watch":
                        logger.info("图片补采跳过账号 %s：另一个补采进程正在运行", wxid)
                        continue
                    _finish(
                        job_id,
                        worker_id,
                        "failed",
                        "另一个图片补采进程正在运行，请稍后重试",
                    )
                    return
            with session_scope() as db:
                update_job = (
                    update(MediaWarmupJob)
                    .where(
                        MediaWarmupJob.id == job_id,
                        MediaWarmupJob.worker_id == worker_id,
                        MediaWarmupJob.status == "running",
                    )
                    .values(
                        scanned=MediaWarmupJob.scanned + scanned,
                        decoded=MediaWarmupJob.decoded + decoded,
                        matched=MediaWarmupJob.matched + matched,
                        pending_remaining=func.greatest(
                            0, MediaWarmupJob.pending_remaining - matched
                        ),
                        lease_expires_at=datetime.now(timezone.utc) + LEASE,
                    )
                )
                if mode == "watch":
                    update_job = update_job.values(last_scan_at=pass_started_at)
                updated = db.execute(update_job)
                if not updated.rowcount:
                    raise OwnershipLost("task ownership lost")

            if matched:
                logger.info("图片补采入库 %s 张（任务 %s）", matched, job_id)
            if mode != "watch":
                _finish(job_id, worker_id, "completed")
                return
            if datetime.now(timezone.utc) >= deadline:
                _finish(job_id, worker_id, "completed")
                return
            # Hand the worker back to the main loop and re-arm this watch pass.
            # Otherwise a 240-minute watch would block collection and backfills.
            with session_scope() as db:
                updated = db.execute(
                    update(MediaWarmupJob)
                    .where(
                        MediaWarmupJob.id == job_id,
                        MediaWarmupJob.worker_id == worker_id,
                        MediaWarmupJob.status == "running",
                    )
                    .values(
                        status="pending",
                        next_pass_at=datetime.now(timezone.utc)
                        + timedelta(seconds=WATCH_INTERVAL),
                        worker_id=None,
                        lease_expires_at=None,
                    )
                )
                if not updated.rowcount:
                    raise OwnershipLost("task ownership lost")
            return
    except OwnershipLost:
        _finish(job_id, worker_id, "cancelled")
        logger.info("图片补采任务 %s 的所有权变化或已请求停止，本轮结束", job_id)
    except Exception as exc:
        logger.exception("图片补采任务 %s 执行失败", job_id)
        _finish(job_id, worker_id, "failed", f"图片补采执行失败：{type(exc).__name__}")
