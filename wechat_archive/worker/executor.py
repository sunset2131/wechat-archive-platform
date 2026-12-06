"""Execute one claimed channel run."""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text, update

from ..archive.service import (
    CollectionStats,
    collect_conversation_messages,
    discover_account_paths,
    record_source_shards,
    snapshot_sources,
    sync_account_metadata,
)
from ..collector.snapshot import Snapshotter
from ..config import BASE_DIR, get_settings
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
from ..db.session import session_scope
from ..logging import get_logger
from ..services.notifications import notify_failure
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
    run.log_count = (run.log_count or 0) + 1


def _heartbeat(
    run_id: int,
    worker_id: str,
    lease_generation: int,
    stop: threading.Event,
) -> None:
    while not stop.wait(30):
        now = datetime.now(timezone.utc)
        try:
            with session_scope() as hb:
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
            logger.warning("heartbeat failed for run %s: %s", run_id, exc)
            return


def _merge(total: CollectionStats, item: CollectionStats) -> None:
    total.conversations += item.conversations
    total.seen += item.seen
    total.inserted += item.inserted
    total.updated += item.updated
    total.errors.extend(item.errors)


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


def execute_run(run_id: int, worker_id: str | None = None) -> RunOutcome:
    settings = get_settings()
    stats = CollectionStats()
    outcome = RunOutcome("failed", stats, "execution did not start")
    stop = threading.Event()
    heartbeat: threading.Thread | None = None
    lease_generation: int | None = None

    try:
        with session_scope() as db:
            run = db.get(ChannelRun, run_id)
            if run is None:
                return RunOutcome("failed", stats, "run not found")
            channel = db.get(Channel, run.channel_id)
            if channel is None or run.status != "running":
                return RunOutcome("failed", stats, "run/channel unavailable")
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
                run_id, worker_id, lease_generation, run.whitelist_version
            )
            _log(db, run, "INFO", "run started")

            account = db.get(Account, channel.account_id)
            if account is None:
                raise RuntimeError("account not found")
            paths = next(
                (item for item in discover_account_paths() if item.wxid == account.wxid),
                None,
            )
            if paths is None:
                raise RuntimeError("account config/keys not found")

            temp_root = BASE_DIR / ".archive-tmp"
            temp_root.mkdir(parents=True, exist_ok=True)
            with Snapshotter(temp_root=temp_root) as snapshotter:
                sources = snapshot_sources(paths, snapshotter, db=db, account_id=account.id)
                record_source_shards(db, account.id, sources)
                guard.check(db)
                db.commit()
                if sources.quality == "partial":
                    if settings.allow_partial_snapshot:
                        _log(
                            db,
                            run,
                            "WARNING",
                            "snapshot quality is partial; explicitly accepted",
                        )
                    else:
                        stats.errors.append(
                            "snapshot quality is partial; "
                            "set ARCHIVE_ALLOW_PARTIAL_SNAPSHOT=1 to accept"
                        )
                stats.errors.extend(
                    f"{source}: {message}" for source, message in sources.errors.items()
                )

                metadata = sync_account_metadata(db, account.id, sources)
                guard.check(db)
                db.commit()
                if metadata is None:
                    stats.errors.append("metadata snapshot missing")
                elif not metadata.contact_source_ok or not metadata.session_source_ok:
                    stats.errors.append("metadata source partially unavailable")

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
                for conversation in conversations:
                    item = collect_conversation_messages(
                        db,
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
                    )
                    _merge(stats, item)
                    guard.check(db)
                    db.commit()

                guard.check(db)
                if channel.whitelist_version != run.whitelist_version:
                    stats.errors.append("whitelist changed during run")
                status = "partial" if stats.errors else "success"
                outcome = RunOutcome(status, stats, "; ".join(stats.errors) or None)
                _log(db, run, "INFO", f"run finished with {status}")
    except LeaseLost as exc:
        stats = CollectionStats()
        outcome = RunOutcome("failed", stats, str(exc))
    except Exception as exc:
        logger.exception("run %s failed: %s", run_id, exc)
        outcome = RunOutcome("failed", CollectionStats(), str(exc))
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
            if outcome.status in ("failed", "partial"):
                if finished is not None:
                    _log(db, finished, "ERROR", outcome.error or "run not successful")
            if channel is not None:
                notify_failure(db, channel, finished, outcome.error)
        except Exception as exc:
            logger.exception("finish failed for run %s: %s", run_id, exc)
            outcome.status = "failed"
            outcome.error = f"finish failed: {exc}"
    return outcome
