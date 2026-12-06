"""Entry point: `python -m wechat_archive`."""

from __future__ import annotations

import argparse
import multiprocessing
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

from .config import BASE_DIR, get_settings
from .logging import setup_logging


def _alembic_config(database_url: str) -> Config:
    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def apply_readonly_views() -> None:
    from sqlalchemy import text

    from .db.session import session_scope

    script = (BASE_DIR / "sql" / "readonly_views.sql").read_text(encoding="utf-8")
    with session_scope() as db:
        for statement in script.split(";\n"):
            statement = statement.strip()
            if statement:
                db.execute(text(statement))


def db_upgrade() -> None:
    from .services.bootstrap import ensure_bootstrap_data

    settings = get_settings()
    command.upgrade(_alembic_config(settings.database_url), "head")
    apply_readonly_views()
    ensure_bootstrap_data()


def run_web() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wechat_archive.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        reload=False,
    )


def _start_worker() -> multiprocessing.Process:
    from .worker.loop import run_worker

    process = multiprocessing.Process(target=run_worker, name="wechat-archive-worker")
    process.start()
    return process


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wechat-archive")
    parser.add_argument("--web-only", action="store_true", help="only run Web/API")
    parser.add_argument("--worker-only", action="store_true", help="only run collector worker")
    sub = parser.add_subparsers(dest="command")
    db_parser = sub.add_parser("db", help="database commands")
    db_parser.add_argument("action", choices=["upgrade"], help="db action")
    args = parser.parse_args(argv)

    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)

    if args.command == "db":
        if args.action == "upgrade":
            db_upgrade()
            print("database upgraded")
        return

    if args.web_only and args.worker_only:
        parser.error("--web-only and --worker-only are mutually exclusive")

    if args.worker_only:
        from .worker.loop import run_worker

        run_worker()
        return

    worker = None
    if not args.web_only:
        worker = _start_worker()
    try:
        run_web()
    finally:
        if worker is not None:
            worker.terminate()
            worker.join(timeout=5)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main(sys.argv[1:])
