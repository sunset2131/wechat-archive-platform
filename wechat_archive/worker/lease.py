"""Run lease validation shared by collector and worker."""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelRun
from .scheduler import WHITELIST_CHANGED


class LeaseLost(RuntimeError):
    pass


class WhitelistChanged(LeaseLost):
    pass


class RunLeaseGuard:
    def __init__(
        self,
        run_id: int,
        worker_id: str,
        lease_generation: int,
        whitelist_version: int,
        *,
        channel_id: int | None = None,
        stopping=None,
    ) -> None:
        self.run_id = run_id
        self.worker_id = worker_id
        self.lease_generation = lease_generation
        self.whitelist_version = whitelist_version
        self.channel_id = channel_id
        self.stopping = stopping

    def check(self, db: Session) -> ChannelRun:
        if self.stopping is not None and self.stopping.is_set():
            raise LeaseLost("工作进程正在关闭")
        channel_id = self.channel_id
        if channel_id is None:
            channel_id = db.scalar(select(ChannelRun.channel_id).where(ChannelRun.id == self.run_id))
        if channel_id is None:
            raise LeaseLost("采集运行记录已不存在")
        channel = db.get(Channel, channel_id, with_for_update=True, populate_existing=True)
        if channel is None:
            raise LeaseLost("采集通道已不存在")
        run = db.scalar(
            select(ChannelRun)
            .where(ChannelRun.id == self.run_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if run is None:
            raise LeaseLost("采集运行记录已不存在")
        now = db.scalar(text("SELECT clock_timestamp()"))
        if (
            run.status != "running"
            or run.lease_owner != self.worker_id
            or run.lease_generation != self.lease_generation
            or run.lease_expires_at is None
            or run.lease_expires_at <= now
        ):
            raise LeaseLost("采集任务租约已失效")
        if channel.whitelist_version != self.whitelist_version:
            raise WhitelistChanged(WHITELIST_CHANGED)
        return run

    def checkpoint(self, db: Session, seen: int, inserted: int) -> None:
        update_run_progress(self.check(db), seen, inserted)


def update_run_progress(run: ChannelRun, seen: int, inserted: int) -> None:
    if seen:
        run.messages_seen += seen
        run.messages_inserted += inserted
        run.messages_skipped += seen - inserted
