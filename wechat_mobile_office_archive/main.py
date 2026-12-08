"""FastAPI application factory."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import __version__
from .config import BASE_DIR, get_settings
from .db.session import session_scope
from .logging import get_logger, setup_logging
from .api.channel_api import router as channel_api_router
from .api.channel_ports import ChannelPortManager, clear_removed_port_hints
from .api.exports import router as exports_router
from .api.reader import router as reader_router
from .api.routes import change_admin_password, router as api_router
from .services.bootstrap import ensure_bootstrap_data

logger = get_logger(__name__)
WEB_DIST = BASE_DIR / "web" / "dist"
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _is_reparse_point(path: Path) -> bool:
    """Windows junction/symlink/reparse point detection."""
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _has_reparse_between(base: Path, candidate: Path) -> bool:
    current = candidate
    while True:
        if _is_reparse_point(current):
            return True
        if current == base or current.parent == current:
            return False
        current = current.parent


def _safe_file(base: Path, relative: str) -> Path | None:
    """Resolve a file below base; reject traversal, symlinks and junctions."""
    try:
        resolved = (base / relative).resolve(strict=True)
        resolved.relative_to(base)
    except (OSError, ValueError):
        return None
    if _has_reparse_between(base, resolved):
        return None
    if not resolved.is_file():
        return None
    return resolved


class SafeStaticFiles(StaticFiles):
    """StaticFiles that refuses files outside its real directory or under reparse points."""

    def lookup_path(self, path: str):
        full_path, stat_result = super().lookup_path(path)
        if stat_result is None:
            return "", None
        base = Path(self.directory).resolve()
        try:
            resolved = Path(full_path).resolve(strict=True)
            resolved.relative_to(base)
        except (OSError, ValueError):
            return "", None
        if _has_reparse_between(base, resolved):
            return "", None
        return full_path, stat_result


def _schema_status() -> tuple[bool, str | None]:
    with session_scope() as db:
        version_table = db.execute(text("SELECT to_regclass('public.alembic_version')")).scalar()
        admin_table = db.execute(text("SELECT to_regclass('public.admin_users')")).scalar()
        if version_table is None or admin_table is None:
            return False, None
        version = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return bool(version), version


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_dir)
    try:
        ensure_bootstrap_data()
    except Exception as exc:  # database may not be migrated yet
        logger.warning("跳过初始化数据创建，请先运行 `wechat-mobile-office-archive db upgrade`：%s", exc)
    try:
        clear_removed_port_hints()
    except Exception as exc:
        logger.warning("无法刷新已移除通道的端口状态：%s", exc)
    ports = None
    if settings.enable_channel_ports:
        ports = ChannelPortManager()
        try:
            ports.start()
        except Exception as exc:
            logger.warning("通道端口监听器启动失败：%s", exc)
            ports.stop()
    app.state.channel_ports = ports
    yield
    if ports is not None:
        ports.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="WeChat & Mobile Office Archive", version=__version__, lifespan=lifespan)
    app.include_router(api_router)
    app.include_router(exports_router)
    app.include_router(reader_router)
    app.include_router(channel_api_router)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.scope.get("endpoint") is change_admin_password:
            return JSONResponse(status_code=422, content={"detail": "密码请求字段格式不正确"})
        return await request_validation_exception_handler(request, exc)

    @app.get("/healthz")
    def healthz():
        try:
            with session_scope() as db:
                db.execute(text("SELECT 1"))
            return {"status": "ok", "database": "ok", "version": __version__}
        except Exception as exc:
            logger.error("健康检查失败：%s", exc)
            return JSONResponse(
                status_code=503,
                content={"status": "error", "database": "unavailable", "version": __version__},
            )

    @app.get("/readyz")
    def readyz():
        try:
            ready, version = _schema_status()
        except Exception as exc:
            logger.error("就绪状态检查失败：%s", exc)
            return JSONResponse(
                status_code=503,
                content={"status": "error", "ready": False, "version": __version__},
            )
        if not ready:
            return JSONResponse(
                status_code=503,
                content={
                    "status": "starting",
                    "ready": False,
                    "version": __version__,
                    "hint": "run `wechat-mobile-office-archive db upgrade`",
                },
            )
        return {
            "status": "ok",
            "ready": True,
            "schema_version": version,
            "version": __version__,
        }

    if WEB_DIST.exists() and not _is_reparse_point(WEB_DIST):
        dist = WEB_DIST.resolve()
        index_path = _safe_file(dist, "index.html")
        assets_raw = dist / "assets"
        if not _is_reparse_point(assets_raw) and assets_raw.is_dir():
            app.mount(
                "/assets",
                SafeStaticFiles(directory=assets_raw.resolve(), follow_symlink=False),
                name="assets",
            )

        @app.get("/", include_in_schema=False)
        def index():
            if index_path is None:
                return JSONResponse(status_code=404, content={"detail": "not found"})
            return FileResponse(index_path)

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            candidate = (dist / path).resolve()
            try:
                candidate.relative_to(dist)
            except ValueError:
                return JSONResponse(status_code=404, content={"detail": "not found"})
            safe = _safe_file(dist, path)
            if safe is not None:
                return FileResponse(safe)
            if index_path is None:
                return JSONResponse(status_code=404, content={"detail": "not found"})
            return FileResponse(index_path)
    else:
        @app.get("/", include_in_schema=False)
        def placeholder():
            return {
                "service": "wechat-mobile-office-archive",
                "status": "ok",
                "version": __version__,
                "note": "frontend not built yet",
            }

    return app


app = create_app()
