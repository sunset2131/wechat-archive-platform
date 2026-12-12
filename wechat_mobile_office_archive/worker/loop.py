"""Worker polling loop."""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
from datetime import datetime, timezone

from ..collector.snapshot import Snapshotter
from ..config import get_settings
from ..db.session import session_scope
from ..logging import get_logger, setup_logging
from ..services.accounts import sync_account_rows
from .executor import execute_runs
from .media_backfill import claim_media_backfill, execute_media_backfill, process_mobile_office_media_once
from .media_warmup import claim_media_warmup, execute_media_warmup
from .media_temp_scan import scan_temp_media_once
from .scheduler import claim_runs, reclaim_expired_runs

logger = get_logger(__name__)


def run_worker(stop_event=None) -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stop = stop_event if stop_event is not None else threading.Event()

    def _stop(signum, frame):  # noqa: ANN001
        stop.set()

    if stop_event is None:
        signal.signal(signal.SIGINT, _stop)
    else:
        # 由主进程接收 Ctrl+C 并通过 stop_event 协调关闭，避免子进程同时退出。
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, _stop)

    try:
        with session_scope() as db:
            sync_account_rows(db)
    except Exception as exc:
        logger.warning("工作进程启动时未能发现微信账号：%s", exc)
    logger.info("工作进程已启动：%s", worker_id)
    next_heartbeat = time.monotonic() + 300

    def _scan_temp_media() -> None:
        try:
            recovered = scan_temp_media_once()
            if recovered:
                logger.info("本机临时图片扫描完成：已归档 %s 张图片", recovered)
        except Exception as exc:
            logger.warning("扫描本机图片目录失败，异常类型：%s", type(exc).__name__)

    with Snapshotter(reuse_unchanged=True) as snapshots:
        while not stop.is_set():
            run_ids = []
            media_backfill_id = None
            warmup_id = None
            try:
                with session_scope() as db:
                    reclaim_expired_runs(db, datetime.now(timezone.utc))
                with session_scope() as db:
                    run_ids = [run.id for run in claim_runs(db, worker_id)]
                    if not run_ids:
                        media_backfill_id = claim_media_backfill(db, worker_id)
                        if media_backfill_id is None:
                            warmup_id = claim_media_warmup(db, worker_id)
                if run_ids:
                    execute_runs(run_ids, worker_id, snapshot_cache=snapshots, stopping=stop)
                    _scan_temp_media()
                    continue
                if media_backfill_id is not None:
                    if execute_media_backfill(media_backfill_id, worker_id, stopping=stop):
                        _scan_temp_media()
                        continue
                elif warmup_id is not None:
                    execute_media_warmup(warmup_id, worker_id, stopping=stop)
                    _scan_temp_media()
                    continue
                elif process_mobile_office_media_once(stopping=stop):
                    _scan_temp_media()
                    continue
            except Exception as exc:
                logger.exception("工作进程本轮执行失败：%s", exc)
            _scan_temp_media()
            if time.monotonic() >= next_heartbeat:
                logger.info("工作进程运行正常，当前没有待处理的采集任务")
                next_heartbeat = time.monotonic() + 300
            stop.wait(5)
    logger.info("工作进程已停止")
