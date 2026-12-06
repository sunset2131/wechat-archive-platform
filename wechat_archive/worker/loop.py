"""Worker polling loop."""

from __future__ import annotations

import os
import signal
import socket
import time
from datetime import datetime, timezone

from ..config import get_settings
from ..db.session import session_scope
from ..logging import get_logger, setup_logging
from ..services.accounts import sync_account_rows
from .executor import execute_run
from .scheduler import claim_run, reclaim_expired_runs

logger = get_logger(__name__)


def run_worker() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    worker_id = f"{socket.gethostname()}:{os.getpid()}"
    stop = False

    def _stop(signum, frame):  # noqa: ANN001
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    try:
        with session_scope() as db:
            sync_account_rows(db)
    except Exception as exc:
        logger.warning("account discovery on worker start failed: %s", exc)
    logger.info("worker started: %s", worker_id)
    while not stop:
        run_id = None
        try:
            with session_scope() as db:
                reclaim_expired_runs(db, datetime.now(timezone.utc))
                run = claim_run(db, worker_id, datetime.now(timezone.utc))
                if run is not None:
                    run_id = run.id
            if run_id is not None:
                execute_run(run_id, worker_id)
                continue
        except Exception as exc:
            logger.exception("worker iteration failed: %s", exc)
        time.sleep(5)
    logger.info("worker stopped")
