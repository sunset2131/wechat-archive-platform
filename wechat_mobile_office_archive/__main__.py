"""Entry point: `python -m wechat_mobile_office_archive`."""

from __future__ import annotations

import argparse
import logging
import multiprocessing
import subprocess
import sys
import threading
from pathlib import Path

from alembic import command
from alembic.config import Config

from .config import BASE_DIR, get_settings
from .logging import setup_logging

logger = logging.getLogger(__name__)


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


def run_web(managed_dir: Path | None = None) -> None:
    import uvicorn

    settings = get_settings()
    config = uvicorn.Config(
        "wechat_mobile_office_archive.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        timeout_graceful_shutdown=10 if managed_dir is not None else None,
    )
    server = uvicorn.Server(config)
    if managed_dir is None:
        server.run()
        return

    finished = threading.Event()
    stop_file = managed_dir / "stop"
    ready_file = managed_dir / "ready"

    def watch_control_files() -> None:
        ready = False
        try:
            while not finished.wait(0.2):
                if stop_file.exists():
                    logger.info("收到后台服务停止请求")
                    server.should_exit = True
                    return
                if server.started and not ready:
                    ready_file.touch()
                    ready = True
        except OSError:
            logger.exception("无法访问后台服务控制目录，正在停止服务")
            server.should_exit = True

    watcher = threading.Thread(target=watch_control_files, name="archive-service-control")
    watcher.start()
    try:
        server.run()
    finally:
        finished.set()
        watcher.join()


def launch_managed_service(control_dir: Path) -> None:
    with (
        (control_dir / "stdout.log").open("wb") as stdout,
        (control_dir / "stderr.log").open("wb") as stderr,
    ):
        process = subprocess.Popen(
            [sys.executable, "-u", "-X", "utf8", "-m", "wechat_mobile_office_archive", "--managed-dir", str(control_dir)],
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            close_fds=True,
            # Venv redirectors and worker children inherit this windowless console.
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    print(process.pid)


def _start_worker(stop_event) -> multiprocessing.Process:
    from .worker.loop import run_worker

    process = multiprocessing.Process(
        target=run_worker, args=(stop_event,), name="wechat-mobile-office-archive-worker"
    )
    process.start()
    return process


def _stop_worker(
    worker: multiprocessing.Process,
    stop_event,
    *,
    graceful_timeout: float = 10,
    terminate_timeout: float = 5,
) -> None:
    """Ask the worker to stop, then escalate if it does not exit in time."""
    stop_event.set()
    worker.join(timeout=graceful_timeout)
    if not worker.is_alive():
        return

    logger.warning("工作进程未能正常退出，正在发送终止信号")
    worker.terminate()
    worker.join(timeout=terminate_timeout)
    if not worker.is_alive():
        return

    kill = getattr(worker, "kill", None)
    if kill is not None:
        logger.error("工作进程未响应终止信号，正在强制结束")
        kill()
        worker.join(timeout=terminate_timeout)
    if worker.is_alive():
        logger.error("多次尝试后工作进程仍未退出")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="wechat-mobile-office-archive")
    parser.add_argument("--web-only", action="store_true", help="only run Web/API")
    parser.add_argument("--worker-only", action="store_true", help="only run collector worker")
    parser.add_argument("--managed-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--launch-managed", type=Path, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command")
    db_parser = sub.add_parser("db", help="database commands")
    db_parser.add_argument("action", choices=["upgrade"], help="db action")
    args = parser.parse_args(argv)
    if args.launch_managed is not None:
        if sys.platform != "win32" or not args.launch_managed.is_dir():
            parser.error("后台启动需要 Windows 和有效的服务控制目录")
        launch_managed_service(args.launch_managed)
        return
    if args.managed_dir is not None and (args.command or args.worker_only or not args.managed_dir.is_dir()):
        parser.error("后台启动需要有效的服务控制目录和 Web 进程")

    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)

    if args.command == "db":
        if args.action == "upgrade":
            db_upgrade()
            print("数据库升级完成")
        return

    if args.web_only and args.worker_only:
        parser.error("--web-only and --worker-only are mutually exclusive")

    if args.worker_only:
        from .worker.loop import run_worker

        run_worker()
        return

    worker = None
    if not args.web_only:
        stop_worker = multiprocessing.Event()
        worker = _start_worker(stop_worker)
    try:
        run_web(args.managed_dir)
    except KeyboardInterrupt:
        logger.info("收到关闭请求")
    finally:
        if worker is not None:
            _stop_worker(worker, stop_worker)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main(sys.argv[1:])
