"""Execute one claimed channel run."""

from __future__ import annotations

import re
import threading

from sqlalchemy import func, select, text, update

from ..archive.service import (
    CollectionStats,
    collect_conversation_messages,
    collection_lock_key,
    discover_account_paths,
    record_source_shards,
    snapshot_sources,
    sync_account_metadata,
)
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
from .lease import LeaseLost, RunLeaseGuard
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
    run_id: int,
    worker_id: str,
    lease_generation: int,
    stop: threading.Event,
) -> None:
    while not stop.wait(30):
        try:
            with session_scope() as hb:
                hb.execute(text("SET LOCAL lock_timeout = '5s'"))
                result = hb.execute(
                    update(ChannelRun)
                    .where(
                        ChannelRun.id == run_id,
                        ChannelRun.status == "running",
                        ChannelRun.lease_owner == worker_id,
                        ChannelRun.lease_generation == lease_generation,
                        ChannelRun.lease_expires_at.is_not(None),
                        ChannelRun.lease_expires_at > func.clock_timestamp(),
                    )
                    .values(
                        lease_expires_at=func.clock_timestamp()
                        + text("interval '120 seconds'")
                    )
                    .execution_options(synchronize_session=False)
                )
                if result.rowcount == 0:
                    return
        except Exception as exc:
            logger.warning("运行记录 %s 的租约续期失败：%s", run_id, exc)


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


def execute_run(
    run_id: int,
    worker_id: str | None = None,
    *,
    snapshot_cache: Snapshotter | None = None,
    stopping=None,
) -> RunOutcome:
    settings = get_settings()
    stats = CollectionStats()
    outcome = RunOutcome("failed", stats, "采集任务尚未开始执行")
    stop = threading.Event()
    heartbeat: threading.Thread | None = None
    lease_generation: int | None = None

    try:
        with session_scope() as db:
            run = db.get(ChannelRun, run_id)
            if run is None:
                return RunOutcome("failed", stats, "未找到采集运行记录")
            channel = db.get(Channel, run.channel_id)
            if channel is None or run.status != "running":
                return RunOutcome("failed", stats, "采集记录或通道不可用")
            lease_generation = run.lease_generation
            if worker_id is None:
                worker_id = run.lease_owner
            if not worker_id:
                raise LeaseLost("run has no lease owner")

            heartbeat = threading.Thread(
                target=_heartbeat,
                args=(run_id, worker_id, lease_generation, stop),
                daemon=True,
            )
            heartbeat.start()
            guard = RunLeaseGuard(
                run_id, worker_id, lease_generation, run.whitelist_version, stopping=stopping
            )
            guard.check(db)
            _log(db, run, "INFO", "采集任务已开始")
            db.commit()

            account = db.get(Account, channel.account_id)
            if account is None:
                raise RuntimeError("未找到通道绑定的微信账号")
            paths = next(
                (item for item in discover_account_paths() if item.wxid == account.wxid),
                None,
            )
            if paths is None:
                raise RuntimeError("未找到微信账号配置或数据库密钥")

            snapshot_scope = snapshot_cache.run_scope() if snapshot_cache is not None else Snapshotter()
            with snapshot_scope as snapshotter:
                _log(db, run, "INFO", "正在为微信数据库创建快照")
                db.commit()
                sources = snapshot_sources(paths, snapshotter, db=db, account_id=account.id)
                record_source_shards(db, account.id, sources)
                guard.check(db)
                _log(
                    db,
                    run,
                    "INFO",
                    f"数据库快照已就绪：消息分片 {len(sources.message_paths)} 个，"
                    f"快照质量={'部分' if sources.quality == 'partial' else '完整'}",
                    {
                        "message_shards": len(sources.message_paths),
                        "quality": sources.quality,
                        "source_errors": len(sources.errors),
                    },
                )
                if sources.quality == "partial":
                    if allow_partial_snapshot(db):
                        _log(
                            db,
                            run,
                            "INFO",
                            "已根据当前设置接受复制快照",
                        )
                    else:
                        message = "复制快照的一致性范围有限"
                        stats.errors.append(message)
                        _log(db, run, "WARNING", message)
                stats.errors.extend(
                    f"{source}: {message}" for source, message in sources.errors.items()
                )
                db.commit()

                _log(db, run, "INFO", "正在同步账号联系人和会话信息")
                db.commit()
                metadata = sync_account_metadata(db, account.id, sources)
                guard.check(db)
                if metadata is not None:
                    _log(
                        db,
                        run,
                        "INFO",
                        f"账号信息已就绪：联系人 {metadata.contacts} 个，"
                        f"会话 {metadata.conversations} 个",
                        {
                            "contacts": metadata.contacts,
                            "conversations": metadata.conversations,
                            "contact_source_ok": metadata.contact_source_ok,
                            "session_source_ok": metadata.session_source_ok,
                        },
                    )
                else:
                    _log(db, run, "WARNING", "账号联系人和会话信息快照不可用")
                db.commit()
                if metadata is None:
                    stats.errors.append("缺少账号联系人和会话信息快照")
                elif not metadata.contact_source_ok or not metadata.session_source_ok:
                    stats.errors.append("账号联系人或会话信息数据源不完整")

                names = {
                    contact.username: contact.display_name
                    for contact in db.scalars(
                        select(Contact).where(Contact.account_id == account.id)
                    )
                }
                self_username = account.wxid
                suffix = re.fullmatch(r"(.+)_[0-9a-fA-F]{4,}", account.wxid)
                if suffix:
                    self_username = suffix.group(1)
                if self_username in names:
                    account.display_name = names[self_username]
                conversations = db.scalars(
                    select(Conversation)
                    .join(
                        ChannelSource,
                        (ChannelSource.conversation_id == Conversation.id)
                        & (ChannelSource.account_id == Conversation.account_id),
                    )
                    .where(ChannelSource.channel_id == channel.id)
                ).all()
                _log(db, run, "INFO", f"开始采集 {len(conversations)} 个会话")
                db.commit()
                for conversation in conversations:
                    _log(
                        db,
                        run,
                        "INFO",
                        f"开始采集会话 {conversation.id}：{conversation.display_name}",
                        {"conversation_id": conversation.id},
                    )
                    db.commit()
                    with advisory_session(collection_lock_key(account.id)) as writer_db:
                        item = collect_conversation_messages(
                            writer_db,
                            account.id,
                            conversation,
                            sources,
                            names=names,
                            display_name_fn=lambda username, names_dict: names_dict.get(
                                username, username
                            ),
                            self_username=self_username,
                            guard=guard,
                            max_messages=settings.max_messages_per_run,
                            commit_batches=True,
                            progress_callback=lambda progress, conversation_id=conversation.id: _record_progress(
                                run.id,
                                worker_id,
                                lease_generation,
                                conversation_id,
                                progress,
                            ),
                        )
                    _merge(stats, item)
                    _log(
                        db,
                        run,
                        "INFO",
                        f"会话 {conversation.id} 采集完成：扫描 {item.seen} 条，"
                        f"新增 {item.inserted} 条，更新 {item.updated} 条",
                        {
                            "conversation_id": conversation.id,
                            "seen": item.seen,
                            "inserted": item.inserted,
                            "updated": item.updated,
                            "errors": len(item.errors),
                        },
                    )
                    db.commit()

                guard.check(db)
                if channel.whitelist_version != run.whitelist_version:
                    stats.errors.append("采集期间通道白名单发生变化")
                status = "partial" if stats.errors else "success"
                outcome = RunOutcome(status, stats, "；".join(dict.fromkeys(stats.errors)) or None)
                _log(
                    db,
                    run,
                    "INFO",
                    f"采集汇总：会话 {stats.conversations} 个，扫描 {stats.seen} 条，"
                    f"新增 {stats.inserted} 条，更新 {stats.updated} 条，"
                    f"状态={'部分成功' if status == 'partial' else '成功'}",
                    {
                        "conversations": stats.conversations,
                        "seen": stats.seen,
                        "inserted": stats.inserted,
                        "updated": stats.updated,
                        "errors": len(stats.errors),
                        "status": status,
                    },
                )
    except LeaseLost as exc:
        outcome = RunOutcome("failed", stats, str(exc))
    except Exception as exc:
        logger.exception("采集任务 %s 执行失败：%s", run_id, exc)
        outcome = RunOutcome("failed", stats, str(exc))
    finally:
        stop.set()
        if heartbeat is not None:
            heartbeat.join(timeout=2)

    with session_scope() as db:
        run = db.get(ChannelRun, run_id)
        if run is None or run.status != "running":
            return outcome
        channel = db.get(Channel, run.channel_id)
        if channel is not None:
            outcome.messages_in_scope = _in_scope_count(db, channel)
        try:
            finish_run(
                db,
                run,
                outcome,
                worker_id=worker_id,
                lease_generation=lease_generation,
            )
            finished = db.get(ChannelRun, run_id)
            if finished is not None:
                outcome.status = finished.status
                outcome.error = finished.error
                outcome.messages_in_scope = finished.messages_in_scope
                outcome.stats.seen = finished.messages_seen
                outcome.stats.inserted = finished.messages_inserted
            if outcome.status in ("failed", "partial"):
                if finished is not None:
                    _log(db, finished, "ERROR", outcome.error or "采集任务未成功完成")
            if channel is not None:
                notify_failure(db, channel, finished, outcome.error)
        except Exception as exc:
            logger.exception("采集任务 %s 收尾失败：%s", run_id, exc)
            outcome.status = "failed"
            outcome.error = f"采集任务收尾失败：{exc}"
    return outcome
