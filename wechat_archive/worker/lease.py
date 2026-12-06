"""Run lease validation shared by collector and worker."""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelRun


class LeaseLost(RuntimeError):
    pass


class RunLeaseGuard:
    def __init__(
        self,
        run_id: int,
        worker_id: str,
        lease_generation: int,
        whitelist_version: int,
        *,
        stopping=None,
    ) -> None:
        self.run_id = run_id
        self.worker_id = worker_id
        self.lease_generation = lease_generation
        self.whitelist_version = whitelist_version
        self.stopping = stopping

    def check(self, db: Session) -> ChannelRun:
        if self.stopping is not None and self.stopping.is_set():
            raise LeaseLost("工作进程正在关闭")
        run = db.scalar(
            select(ChannelRun)
            .where(ChannelRun.id == self.run_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if run is None:
            raise LeaseLost("采集运行记录已不存在")
        channel = db.scalar(
            select(Channel)
            .where(Channel.id == run.channel_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        now = db.scalar(text("SELECT clock_timestamp()"))
        if (
            run.status != "running"
            or run.lease_owner != self.worker_id
            or run.lease_generation != self.lease_generation
            or run.lease_expires_at is None
            or run.lease_expires_at <= now
        ):
            raise LeaseLost("采集任务租约已失效")
        if channel is None or channel.whitelist_version != self.whitelist_version:
            raise LeaseLost("采集期间通道白名单发生变化")
        return run
