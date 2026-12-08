"""Execute one account snapshot for one or more claimed channel runs."""

from __future__ import annotations

import re
import threading
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from ..archive.service import (
    CollectionStats,
    SourceSnapshots,
    collect_conversation_messages,
    collection_lock_key,
    discover_account_paths,
    record_source_shards,
    snapshot_sources,
    sync_account_metadata,
)
from ..archive.mobile_office import collect_mobile_office_conversation
from ..collector.snapshot import Snapshotter
from ..config import get_settings
from ..db.models import (
    Account,
    Channel,
    ChannelRun,
    ChannelSource,
    Contact,
    Conversation,
    Message,
    RunLog,
)
from ..db.session import advisory_session, session_scope
from ..logging import get_logger
from ..services.notifications import notify_failure
from ..services.snapshot_policy import allow_partial_snapshot
from .lease import LeaseLost, RunLeaseGuard, WhitelistChanged, update_run_progress
from .scheduler import RunOutcome, finish_run

logger = get_logger(__name__)


def _log(db, run: ChannelRun, level: str, message: str, context: dict | None = None) -> None:
    db.add(
        RunLog(
            run_id=run.id,
            level=level,
            message=message,
            context=context or {},
        )
    )
    db.execute(
        update(ChannelRun)
        .where(ChannelRun.id == run.id)
        .values(log_count=func.coalesce(ChannelRun.log_count, 0) + 1)
        .execution_options(synchronize_session=False)
    )
    db.expire(run, ["log_count"])


def _heartbeat(
    members: list[RunLeaseGuard],
    worker_id: str,
    stop: threading.Event,
) -> None:
    while not stop.wait(30):
        remaining = []
        for guard in members:
            if stop.is_set():
                return
            try:
                with session_scope() as hb:
                    hb.execute(text("SET LOCAL lock_timeout = '5s'"))
                    result = hb.execute(
                        update(ChannelRun)
                        .where(
                            ChannelRun.id == guard.run_id,
                            ChannelRun.status == "running",
                            ChannelRun.lease_owner == worker_id,
                            ChannelRun.lease_generation == guard.lease_generation,
                            ChannelRun.lease_expires_at > func.clock_timestamp(),
                        )
                        .values(lease_expires_at=func.clock_timestamp() + text("interval '120 seconds'"))
                    )
                    if result.rowcount:
                        remaining.append(guard)
            except Exception as exc:
                remaining.append(guard)
                logger.warning("运行记录 %s 的租约续期失败：%s", guard.run_id, exc)
        if not remaining:
            return
        members = remaining


def _merge(total: CollectionStats, item: CollectionStats) -> None:
    total.conversations += item.conversations
    total.seen += item.seen
    total.inserted += item.inserted
    total.updated += item.updated
    total.errors.extend(item.errors)


def _record_progress(
    run_id: int,
    worker_id: str,
    lease_generation: int,
    conversation_id: int,
    stats: CollectionStats,
) -> None:
    try:
        with session_scope() as db:
            run = db.get(ChannelRun, run_id)
            if (
                run is None
                or run.status != "running"
                or run.lease_owner != worker_id
                or run.lease_generation != lease_generation
            ):
                return
            _log(
                db,
                run,
                "INFO",
                f"会话 {conversation_id} 采集进度："
                f"已扫描 {stats.seen} 条，新增 {stats.inserted} 条，更新 {stats.updated} 条",
                {
                    "conversation_id": conversation_id,
                    "seen": stats.seen,
                    "inserted": stats.inserted,
                    "updated": stats.updated,
                },
            )
            db.commit()
    except Exception as exc:
        logger.warning("无法记录运行 %s 的采集进度，异常类型：%s", run_id, type(exc).__name__)


def _in_scope_count(db, channel: Channel) -> int:
    return int(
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


@dataclass
class _Member:
    guard: RunLeaseGuard
    stats: CollectionStats = field(default_factory=CollectionStats)
    invalidation: LeaseLost | None = None


class _ConversationGuard:
    """Validate subscribers in channel order and credit each committed write once."""

    def __init__(self, members: list[_Member]) -> None:
        self.members = members

    def live_runs(self, db: Session) -> Iterator[tuple[_Member, ChannelRun]]:
        for member in self.members:
            if member.invalidation is not None:
                continue
            try:
                yield member, member.guard.check(db)
            except LeaseLost as exc:
                member.invalidation = exc

    def checkpoint(self, db: Session, seen: int = 0, inserted: int = 0) -> None:
        active = list(self.live_runs(db))
        if not active:
            raise LeaseLost("会话已没有有效采集任务")
        for _, run in active:
            update_run_progress(run, seen, inserted)


def _log_group(
    db: Session,
    subscribers: _ConversationGuard,
    level: str,
    message: str,
    context: dict | None = None,
) -> bool:
    live = list(subscribers.live_runs(db))
    for _, run in live:
        _log(db, run, level, message, context)
    db.commit()
    return bool(live)


def _prepare_account(
    db: Session, subscribers: _ConversationGuard, account: Account, snapshotter: Snapshotter,
) -> tuple[SourceSnapshots, list[str]]:
    paths = next((item for item in discover_account_paths() if item.wxid == account.wxid), None)
    if paths is None:
        raise RuntimeError("未找到微信账号配置或数据库密钥")
    if not _log_group(db, subscribers, "INFO", "正在为微信数据库创建快照"):
        raise LeaseLost("账号已没有有效采集任务")
    sources = snapshot_sources(paths, snapshotter, db=db, account_id=account.id)
    record_source_shards(db, account.id, sources)
    subscribers.checkpoint(db)
    db.commit()

    _log_group(
        db, subscribers, "INFO",
        f"数据库快照已就绪：消息分片 {len(sources.message_paths)} 个，"
        f"快照质量={'部分' if sources.quality == 'partial' else '完整'}",
        {"message_shards": len(sources.message_paths), "quality": sources.quality,
         "source_errors": len(sources.errors)},
    )
    errors = [f"{source}: {error}" for source, error in sources.errors.items()]
    if sources.quality == "partial":
        if allow_partial_snapshot(db):
            _log_group(db, subscribers, "INFO", "已根据当前设置接受复制快照")
        else:
            message = "复制快照的一致性范围有限"
            errors.append(message)
            _log_group(db, subscribers, "WARNING", message)

    if not _log_group(db, subscribers, "INFO", "正在同步账号联系人和会话信息"):
        raise LeaseLost("账号已没有有效采集任务")
    metadata = sync_account_metadata(db, account.id, sources)
    subscribers.checkpoint(db)
    db.commit()
    if metadata is None:
        errors.append("缺少账号联系人和会话信息快照")
        _log_group(db, subscribers, "WARNING", "账号联系人和会话信息快照不可用")
    else:
        _log_group(
            db, subscribers, "INFO",
            f"账号信息已就绪：联系人 {metadata.contacts} 个，会话 {metadata.conversations} 个",
            {"contacts": metadata.contacts, "conversations": metadata.conversations,
             "contact_source_ok": metadata.contact_source_ok, "session_source_ok": metadata.session_source_ok},
        )
        if not metadata.contact_source_ok or not metadata.session_source_ok:
            errors.append("账号联系人或会话信息数据源不完整")
    return sources, errors


def _collect_account(
    db: Session, members: list[_Member], account: Account, snapshotter: Snapshotter,
    worker_id: str, stopping,
) -> None:
    group = _ConversationGuard(members)
    live = list(group.live_runs(db))
    if not live:
        return
    by_channel = {run.channel_id: member for member, run in live}
    for member, run in live:
        _log(db, run, "INFO", "采集任务已开始")
        if run.collection_batch_id:
            _log(db, run, "INFO", "同账号合并采集，共享快照和会话扫描", {
                "collection_batch_id": run.collection_batch_id,
                "collection_batch_size": run.collection_batch_size,
            })
    subscriptions: dict[int, list[_Member]] = defaultdict(list)
    conversations: dict[int, Conversation] = {}
    by_run: dict[int, int] = defaultdict(int)
    for channel_id, conversation in db.execute(
        select(ChannelSource.channel_id, Conversation)
        .join(
            Conversation,
            (ChannelSource.conversation_id == Conversation.id)
            & (ChannelSource.account_id == Conversation.account_id),
        )
        .where(ChannelSource.channel_id.in_(by_channel), ChannelSource.account_id == account.id)
        .order_by(Conversation.id, ChannelSource.channel_id)
    ):
        member = by_channel[channel_id]
        subscriptions[conversation.id].append(member)
        by_run[member.guard.run_id] += 1
        conversations[conversation.id] = conversation
    db.commit()

    if account.source_type == "mobile_office":
        for conversation_id, conversation in conversations.items():
            if stopping is not None and stopping.is_set():
                raise LeaseLost("工作进程正在关闭")
            guard = _ConversationGuard(subscriptions[conversation_id])
            context = {"conversation_id": conversation_id}
            if not _log_group(db, guard, "INFO", f"开始采集移动办公群 {conversation_id}", context):
                continue
            try:
                with advisory_session(collection_lock_key(account.id)) as writer_db:
                    item = collect_mobile_office_conversation(
                        writer_db,
                        account,
                        conversation,
                        max_messages=get_settings().max_messages_per_run,
                        guard=guard,
                    )
            except LeaseLost:
                continue
            except Exception as exc:
                logger.error(
                    "移动办公群 %s 采集失败，异常类型：%s",
                    conversation_id,
                    type(exc).__name__,
                )
                message = f"移动办公群 {conversation_id} 采集失败：{type(exc).__name__}"
                for member, run in list(guard.live_runs(db)):
                    member.stats.errors.append(message)
                    _log(db, run, "ERROR", message, context)
                db.commit()
                continue
            for member, run in list(guard.live_runs(db)):
                _merge(member.stats, item)
                _log(
                    db,
                    run,
                    "INFO",
                    f"移动办公群采集完成：扫描 {item.seen} 条，新增 {item.inserted} 条",
                    {**context, "seen": item.seen, "inserted": item.inserted, "errors": len(item.errors)},
                )
            db.commit()
        return

    sources, errors = _prepare_account(db, group, account, snapshotter)
    names = {
        contact.username: contact.display_name
        for contact in db.scalars(select(Contact).where(Contact.account_id == account.id))
    }
    suffix = re.fullmatch(r"(.+)_[0-9a-fA-F]{4,}", account.wxid)
    self_username = suffix.group(1) if suffix else account.wxid
    if self_username in names:
        account.display_name = names[self_username]
    for member, run in group.live_runs(db):
        member.stats.errors.extend(errors)
        _log(db, run, "INFO", f"开始采集 {by_run[run.id]} 个会话")
    db.commit()
    max_messages = get_settings().max_messages_per_run

    for conversation_id, conversation in conversations.items():
        if stopping is not None and stopping.is_set():
            raise LeaseLost("工作进程正在关闭")
        guard = _ConversationGuard(subscriptions[conversation_id])
        context = {"conversation_id": conversation_id}
        if not _log_group(db, guard, "INFO",
                          f"开始采集会话 {conversation_id}：{conversation.display_name}", context):
            continue

        def record_progress(progress):
            for member in guard.members:
                if member.invalidation is None:
                    _record_progress(
                        member.guard.run_id, worker_id, member.guard.lease_generation,
                        conversation_id, progress,
                    )

        try:
            with advisory_session(collection_lock_key(account.id)) as writer_db:
                item = collect_conversation_messages(
                    writer_db, account.id, conversation, sources,
                    names=names, display_name_fn=lambda username, lookup: lookup.get(username, username),
                    self_username=self_username, guard=guard, max_messages=max_messages,
                    commit_batches=True, progress_callback=record_progress,
                )
        except LeaseLost:
            continue
        except Exception as exc:
            logger.exception("采集会话 %s 失败", conversation_id)
            message = f"会话 {conversation_id} 采集失败：{type(exc).__name__}"
            for member, run in list(guard.live_runs(db)):
                member.stats.errors.append(message)
                _log(db, run, "ERROR", message, context)
            db.commit()
            continue

        for member, run in list(guard.live_runs(db)):
            _merge(member.stats, item)
            _log(
                db, run, "INFO",
                f"会话 {conversation_id} 采集完成：扫描 {item.seen} 条，"
                f"新增 {item.inserted} 条，更新 {item.updated} 条",
                {**context, "seen": item.seen, "inserted": item.inserted,
                 "updated": item.updated, "errors": len(item.errors)},
            )
        db.commit()


def _finish_member(member: _Member, outcome: RunOutcome, worker_id: str) -> RunOutcome:
    guard = member.guard
    try:
        with session_scope() as db:
            run = db.get(ChannelRun, guard.run_id)
            if (
                run is None or run.status != "running" or run.lease_owner != worker_id
                or run.lease_generation != guard.lease_generation
            ):
                return outcome
            channel = db.get(Channel, run.channel_id, with_for_update=True)
            if channel is None:
                return outcome
            outcome.messages_in_scope = _in_scope_count(db, channel)
            finish_run(db, run, outcome, worker_id=worker_id, lease_generation=guard.lease_generation)
            outcome.status = run.status
            outcome.error = run.error
            outcome.stats.seen = run.messages_seen
            outcome.stats.inserted = run.messages_inserted
            status_label = {"success": "成功", "partial": "部分成功", "failed": "失败"}[run.status]
            _log(
                db, run, "INFO",
                f"采集汇总：会话 {run.conversations_total} 个，扫描 {run.messages_seen} 条，"
                f"新增 {run.messages_inserted} 条，更新 {outcome.stats.updated} 条，状态={status_label}",
                {"conversations": run.conversations_total, "seen": run.messages_seen,
                 "inserted": run.messages_inserted, "updated": outcome.stats.updated,
                 "errors": len(outcome.stats.errors), "status": run.status},
            )
            if outcome.status in ("failed", "partial"):
                _log(db, run, "ERROR", outcome.error or "采集任务未成功完成")
        if outcome.status in ("failed", "partial"):
            with session_scope() as db:
                run = db.get(ChannelRun, guard.run_id)
                if run is not None:
                    channel = db.get(Channel, run.channel_id, with_for_update=True)
                    if channel is not None:
                        notify_failure(db, channel, run, outcome.error)
    except Exception:
        logger.exception("采集任务 %s 收尾失败", guard.run_id)
    return outcome


def execute_runs(
    run_ids: list[int],
    worker_id: str,
    *,
    snapshot_cache: Snapshotter | None = None,
    stopping=None,
) -> dict[int, RunOutcome]:
    members: list[_Member] = []
    outcomes: dict[int, RunOutcome] = {}
    stop = threading.Event()
    heartbeat = None
    account_error = None
    try:
        with session_scope() as db:
            accounts = set()
            for run, channel in db.execute(
                select(ChannelRun, Channel)
                .join(Channel, Channel.id == ChannelRun.channel_id)
                .where(
                    ChannelRun.id.in_(run_ids), ChannelRun.status == "running",
                    ChannelRun.lease_owner == worker_id,
                )
                .order_by(Channel.id)
            ):
                accounts.add(channel.account_id)
                members.append(_Member(RunLeaseGuard(
                    run.id, worker_id, run.lease_generation, run.whitelist_version,
                    channel_id=channel.id, stopping=stopping,
                )))
            if not members:
                return outcomes
            if len(accounts) != 1:
                raise ValueError("采集批次包含多个账号")
            account = db.get(Account, next(iter(accounts)))
            if account is None:
                raise RuntimeError("未找到通道绑定的微信账号")
            heartbeat = threading.Thread(
                target=_heartbeat, args=([member.guard for member in members], worker_id, stop),
                daemon=True,
            )
            heartbeat.start()
            snapshot_scope = snapshot_cache.run_scope() if snapshot_cache is not None else Snapshotter()
            with snapshot_scope as snapshotter:
                _collect_account(db, members, account, snapshotter, worker_id, stopping)
    except LeaseLost as exc:
        account_error = str(exc)
    except Exception as exc:
        logger.exception("账号采集失败，运行记录 %s", run_ids)
        account_error = str(exc)
    finally:
        try:
            for member in members:
                stats = member.stats
                if member.invalidation is not None:
                    stats.errors.append(str(member.invalidation))
                    status = "partial" if isinstance(member.invalidation, WhitelistChanged) else "failed"
                elif account_error:
                    stats.errors.append(account_error)
                    status = "failed"
                else:
                    status = "partial" if stats.errors else "success"
                outcome = RunOutcome(status, stats, "；".join(dict.fromkeys(stats.errors)) or None)
                outcomes[member.guard.run_id] = _finish_member(member, outcome, worker_id)
        finally:
            stop.set()
            if heartbeat is not None:
                heartbeat.join(timeout=2)
    return outcomes


def execute_run(
    run_id: int,
    worker_id: str | None = None,
    *,
    snapshot_cache: Snapshotter | None = None,
    stopping=None,
) -> RunOutcome:
    if worker_id is None:
        with session_scope() as db:
            worker_id = db.scalar(select(ChannelRun.lease_owner).where(ChannelRun.id == run_id))
    if worker_id is not None:
        outcomes = execute_runs([run_id], worker_id, snapshot_cache=snapshot_cache, stopping=stopping)
        if run_id in outcomes:
            return outcomes[run_id]
    return RunOutcome("failed", CollectionStats(), "未找到有效采集运行记录")
