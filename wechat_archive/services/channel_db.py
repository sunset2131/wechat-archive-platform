"""Per-channel PostgreSQL read-only roles and views."""

from __future__ import annotations

import secrets
import time
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelDbRole
from ..security import decrypt_secret, encrypt_secret
from ..logging import get_logger

logger = get_logger(__name__)


def _ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _role_names(channel_id: int) -> tuple[str, str]:
    return f"wa_channel_{channel_id}", f"channel_{channel_id}"


@contextmanager
def channel_db_lock(db: Session, channel_id: int):
    """Serialize role/whitelist/password changes across transactions."""
    key = db.execute(
        text("SELECT hashtextextended(:key, 0)"),
        {"key": f"wechat-channel-db:{channel_id}"},
    ).scalar()
    db.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
    try:
        yield
    finally:
        try:
            db.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
            db.commit()
        except Exception:
            db.rollback()


def _create_views(db: Session, channel_id: int, schema: str) -> None:
    quoted_schema = _ident(schema)
    db.execute(text(f"CREATE SCHEMA IF NOT EXISTS {quoted_schema}"))
    db.execute(
        text(
            f"""
            CREATE OR REPLACE VIEW {quoted_schema}.v_sources AS
            SELECT
                cs.channel_id,
                cs.conversation_id,
                conv.username,
                COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS display_name,
                conv.kind,
                conv.is_group,
                cs.last_known_name,
                cs.added_at
            FROM public.channel_sources cs
            JOIN public.conversations conv
              ON conv.id = cs.conversation_id AND conv.account_id = cs.account_id
            WHERE cs.channel_id = {int(channel_id)}
            """
        )
    )
    db.execute(
        text(
            f"""
            CREATE OR REPLACE VIEW {quoted_schema}.v_messages AS
            SELECT
                cs.channel_id,
                cs.conversation_id,
                conv.username,
                COALESCE(NULLIF(conv.display_name, ''), cs.last_known_name, conv.username) AS conversation_display_name,
                m.id AS message_id,
                m.server_id,
                m.create_time,
                m.sender_username,
                m.sender_display_name,
                m.is_self,
                m.msg_type,
                m.content_text,
                m.content_json,
                m.source_db
            FROM public.messages m
            JOIN public.conversations conv
              ON conv.id = m.conversation_id AND conv.account_id = m.account_id
            JOIN public.channel_sources cs
              ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
            WHERE cs.channel_id = {int(channel_id)}
            """
        )
    )


def create_channel_db(db: Session, channel: Channel) -> tuple[str, str]:
    role_name, schema = _role_names(channel.id)
    password = secrets.token_urlsafe(24)
    role = _ident(role_name)
    schema_ident = _ident(schema)
    db.execute(
        text(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {_literal(role_name)}) THEN
                    CREATE ROLE {role} LOGIN PASSWORD {_literal(password)}
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
                END IF;
            END
            $$
            """
        )
    )
    db.execute(text(f"ALTER ROLE {role} PASSWORD {_literal(password)}"))
    _create_views(db, channel.id, schema)
    db.execute(text(f"REVOKE ALL ON SCHEMA public FROM {role}"))
    db.execute(text(f"GRANT USAGE ON SCHEMA {schema_ident} TO {role}"))
    db.execute(
        text(
            f"GRANT SELECT ON {schema_ident}.v_sources, {schema_ident}.v_messages TO {role}"
        )
    )
    record = db.get(ChannelDbRole, channel.id)
    if record is None:
        record = ChannelDbRole(
            channel_id=channel.id,
            role_name=role_name,
            schema_name=schema,
            password_encrypted=encrypt_secret(password),
        )
        db.add(record)
    else:
        record.role_name = role_name
        record.schema_name = schema
        record.password_encrypted = encrypt_secret(password)
        record.rotated_at = None
    db.flush()
    return role_name, password


def rotate_channel_db(db: Session, channel: Channel) -> tuple[str, str]:
    record = db.get(ChannelDbRole, channel.id)
    if record is None:
        return create_channel_db(db, channel)
    password = secrets.token_urlsafe(24)
    db.execute(text(f"ALTER ROLE {_ident(record.role_name)} NOLOGIN"))
    db.commit()
    _stop_role_sessions(db, record.role_name)
    try:
        db.execute(
            text(f"ALTER ROLE {_ident(record.role_name)} PASSWORD {_literal(password)}")
        )
        record = db.get(ChannelDbRole, channel.id)
        record.password_encrypted = encrypt_secret(password)
        from datetime import datetime, timezone

        record.rotated_at = datetime.now(timezone.utc)
        db.commit()
    finally:
        db.execute(text(f"ALTER ROLE {_ident(record.role_name)} LOGIN"))
        db.commit()
    return record.role_name, password


def _terminate_role(db: Session, role_name: str) -> None:
    db.execute(
        text(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE usename = :role AND pid <> pg_backend_pid()"
        ),
        {"role": role_name},
    )


def _stop_role_sessions(db: Session, role_name: str) -> None:
    for _ in range(20):
        _terminate_role(db, role_name)
        db.commit()
        remaining = db.execute(
            text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE usename = :role AND pid <> pg_backend_pid()"
            ),
            {"role": role_name},
        ).scalar()
        if not remaining:
            return
        time.sleep(0.1)
    raise RuntimeError(f"role {role_name} still has active sessions")


def lock_channel_db_access(db: Session, channel_id: int) -> ChannelDbRole | None:
    record = db.get(ChannelDbRole, channel_id)
    if record is None:
        return None
    # NOLOGIN must be committed before terminating sessions so no new
    # connection can slip in between the two steps.
    db.execute(text(f"ALTER ROLE {_ident(record.role_name)} NOLOGIN"))
    db.commit()
    _stop_role_sessions(db, record.role_name)
    return record


def unlock_channel_db_access(db: Session, channel_id: int) -> None:
    record = db.get(ChannelDbRole, channel_id)
    if record is not None:
        db.execute(text(f"ALTER ROLE {_ident(record.role_name)} LOGIN"))


def drop_channel_db(db: Session, channel: Channel) -> None:
    record = db.get(ChannelDbRole, channel.id)
    if record is None:
        return
    role = _ident(record.role_name)
    schema = _ident(record.schema_name)
    db.execute(text(f"ALTER ROLE {role} NOLOGIN"))
    db.commit()
    _stop_role_sessions(db, record.role_name)
    db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    db.execute(text(f"DROP ROLE IF EXISTS {role}"))
