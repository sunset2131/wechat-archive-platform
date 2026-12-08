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

from sqlalchemy import select

from ..archive.media import _account_config_path
from ..db.models import Account, Channel, ChannelSource, Conversation, MediaWarmupJob
from ..db.session import session_scope, try_advisory_session
from ..logging import get_logger
from ..media_warmup.harvest import ensure_xor_key
from ..media_warmup.plan import WarmupTarget, build_plan
from ..media_warmup.sweep import sweep_missing

logger = get_logger(__name__)
LEASE = timedelta(seconds=90)
WATCH_INTERVAL = 5.0


def claim_media_warmup(db, worker_id: str, now: datetime | None = None) -> int | None:
    now = now or datetime.now(timezone.utc)
    job = db.scalar(
        select(MediaWarmupJob)
        .where(
            (MediaWarmupJob.status == "pending")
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
    job.lease_expires_at = now + LEASE
    db.flush()
    return job.id


def _finish(job_id: int, worker_id: str, status: str, error: str | None = None) -> None:
    with session_scope() as db:
        job = db.get(MediaWarmupJob, job_id)
        if job is None or job.worker_id != worker_id:
            return
        job.status = status
        job.error = error
        job.worker_id = None
        job.lease_expires_at = None
        job.finished_at = datetime.now(timezone.utc)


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


def _renew(job_id: int, worker_id: str) -> None:
    with session_scope() as db:
        job = db.get(MediaWarmupJob, job_id)
        if job is not None and job.worker_id == worker_id and job.status == "running":
            job.lease_expires_at = datetime.now(timezone.utc) + LEASE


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
        first_pass = True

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
                if job.pending_total == 0:
                    job.pending_total = len(plan.targets)
                job.pending_remaining = len(plan.targets)
                job.lease_expires_at = datetime.now(timezone.utc) + LEASE
            if not plan.targets:
                _finish(job_id, worker_id, "completed")
                return

            scanned = decoded = matched = 0
            since = None if first_pass else started_at.timestamp() - 5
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
                                _renew(job_id, worker_id)
                                result = sweep_missing(
                                    session,
                                    account,
                                    conversation_targets,
                                    apply=True,
                                    xor_key=xor_key,
                                    since=since,
                                    talker_hash=talker_hashes.get(username),
                                )
                                scanned += result.scanned_files
                                decoded += result.decoded_files
                                matched += len(result.matched)
                                _renew(job_id, worker_id)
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
            first_pass = False
            with session_scope() as db:
                job = db.get(MediaWarmupJob, job_id)
                if job is None:
                    return
                job.scanned += scanned
                job.decoded += decoded
                job.matched += matched
                job.pending_remaining = max(0, job.pending_remaining - matched)
                job.lease_expires_at = datetime.now(timezone.utc) + LEASE

            if matched:
                logger.info("图片补采入库 %s 张（任务 %s）", matched, job_id)
            if mode != "watch":
                _finish(job_id, worker_id, "completed")
                return
            if datetime.now(timezone.utc) >= deadline:
                _finish(job_id, worker_id, "completed")
                return
            time.sleep(WATCH_INTERVAL)
    except Exception as exc:
        logger.exception("图片补采任务 %s 执行失败", job_id)
        _finish(job_id, worker_id, "failed", f"图片补采执行失败：{type(exc).__name__}")
