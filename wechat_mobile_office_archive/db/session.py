"""Engine / session helpers."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from ..config import get_settings

_engine = None
_session_factory: sessionmaker[Session] | None = None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
            future=True,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
            future=True,
        )
    return _session_factory


@contextmanager
def session_scope(bind: Connection | None = None) -> Iterator[Session]:
    factory = get_session_factory()
    session = factory(bind=bind) if bind is not None else factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def advisory_session(key: str) -> Iterator[Session]:
    """Keep a PostgreSQL session lock on one checked-out connection across commits."""
    with get_engine().connect() as connection:
        try:
            connection.execute(text("SELECT pg_advisory_lock(hashtextextended(:key, 0))"), {"key": key})
            connection.commit()
        except BaseException:
            connection.invalidate()
            raise
        try:
            with session_scope(bind=connection) as session:
                yield session
        finally:
            try:
                unlocked = connection.scalar(
                    text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": key}
                )
                if not unlocked:
                    raise RuntimeError("advisory lock was lost")
                connection.commit()
            except BaseException:
                connection.invalidate()
                raise


@contextmanager
def try_advisory_session(key: str) -> Iterator[tuple[Session | None, bool]]:
    """Like advisory_session, but never blocks: yields ``(None, False)`` if busy.

    A background worker must not park forever on a lock held by an operator's
    long-running CLI, because that also stops collection and backfills.
    """
    with get_engine().connect() as connection:
        try:
            acquired = bool(
                connection.scalar(
                    text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"),
                    {"key": key},
                )
            )
            connection.commit()
        except BaseException:
            connection.invalidate()
            raise
        if not acquired:
            yield None, False
            return
        try:
            with session_scope(bind=connection) as session:
                yield session, True
        finally:
            try:
                unlocked = connection.scalar(
                    text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": key}
                )
                if not unlocked:
                    raise RuntimeError("advisory lock was lost")
                connection.commit()
            except BaseException:
                connection.invalidate()
                raise


def get_db() -> Iterator[Session]:
    try:
        with session_scope() as session:
            yield session
    except DBAPIError as exc:
        from ..services.message_visibility import regex_http_error

        error = regex_http_error(exc)
        if error is not None:
            raise error from exc
        raise


def reset_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
