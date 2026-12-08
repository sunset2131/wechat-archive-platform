"""Per-channel PostgreSQL read-only roles and views."""

from __future__ import annotations

import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..db.models import Channel, ChannelDbRole
from ..db.session import advisory_session
from ..security import encrypt_secret


def _ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _role_name(db: Session, channel_id: int) -> str:
    database = db.scalar(text("SELECT current_database()"))
    namespace = sha256(database.encode("utf-8")).hexdigest()[:20]
    return f"wa_{namespace}_channel_{channel_id}"


@contextmanager
def channel_db_lock(db: Session, channel_id: int):
    """Serialize role/whitelist/password changes across transactions."""
    # Release the read-only authentication transaction before taking another pool slot.
    db.rollback()
    with advisory_session(f"wechat-channel-db:{channel_id}") as locked_db:
        yield locked_db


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
            JOIN public.channels c ON c.id = cs.channel_id
            WHERE cs.channel_id = {int(channel_id)}
              AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)
            """
        )
    )
    db.execute(
        text(
            f"""
            CREATE OR REPLACE VIEW {quoted_schema}.v_message_media AS
            SELECT
                cs.channel_id,
                m.conversation_id,
                m.id AS message_id,
                mm.id AS media_id,
                mm.variant,
                mm.status,
                mm.error_summary,
                mm.recovery_hint,
                ma.mime_type,
                ma.size_bytes,
                ma.width,
                ma.height,
                ma.sha256,
                ma.relative_path
            FROM public.message_media mm
            JOIN public.messages m ON m.id = mm.message_id
            JOIN public.channel_sources cs
              ON cs.conversation_id = m.conversation_id AND cs.account_id = m.account_id
            LEFT JOIN public.media_assets ma ON ma.id = mm.asset_id
            JOIN public.channels c ON c.id = cs.channel_id
            WHERE cs.channel_id = {int(channel_id)}
              AND (NOT c.content_regex_enabled OR m.content_text ~* c.content_regex)
            """
        )
    )


def _create_role(db: Session, role_name: str, schema: str, password: str) -> None:
    role = _ident(role_name)
    schema_ident = _ident(schema)
    db.execute(
        text(
            f"CREATE ROLE {role} LOGIN PASSWORD {_literal(password)} "
            "NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT"
        )
    )
    db.execute(text(f"REVOKE ALL ON SCHEMA public FROM {role}"))
    db.execute(text(f"GRANT USAGE ON SCHEMA {schema_ident} TO {role}"))
    db.execute(
        text(
            f"GRANT SELECT ON {schema_ident}.v_sources, {schema_ident}.v_messages, "
            f"{schema_ident}.v_message_media TO {role}"
        )
    )


def create_channel_db(db: Session, channel: Channel) -> tuple[str, str]:
    role_name = _role_name(db, channel.id)
    schema = f"channel_{channel.id}"
    password = secrets.token_urlsafe(24)
    _create_views(db, channel.id, schema)
    _create_role(db, role_name, schema, password)
    db.add(
        ChannelDbRole(
            channel_id=channel.id,
            role_name=role_name,
            schema_name=schema,
            password_encrypted=encrypt_secret(password),
        )
    )
    db.flush()
    return role_name, password


def rotate_channel_db(db: Session, channel: Channel) -> tuple[str, str]:
    record = db.get(ChannelDbRole, channel.id)
    if record is None:
        return create_channel_db(db, channel)
    password = secrets.token_urlsafe(24)
    role_name = _role_name(db, channel.id)
    if record.role_name != role_name:
        # A legacy role may also be used in another database on this server.
        # Remove its grants here and replace the login without rewriting that role.
        old_name = record.role_name
        schema = _ident(record.schema_name)
        old_role = _ident(old_name)
        _create_role(db, role_name, record.schema_name, password)
        db.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {old_role}"))
        db.execute(text(f"REVOKE ALL ON SCHEMA {schema} FROM {old_role}"))
        record.role_name = role_name
        record.password_encrypted = encrypt_secret(password)
        record.rotated_at = datetime.now(timezone.utc)
        db.commit()
        _stop_role_sessions(db, old_name, local_only=True)
        return role_name, password

    with pause_channel_db_access(db, channel.id):
        db.execute(
            text(f"ALTER ROLE {_ident(role_name)} PASSWORD {_literal(password)}")
        )
        record.password_encrypted = encrypt_secret(password)
        record.rotated_at = datetime.now(timezone.utc)
    return record.role_name, password


def _stop_role_sessions(db: Session, role_name: str, *, local_only: bool = False) -> None:
    matching = (
        " FROM pg_stat_activity WHERE usename = :role AND pid <> pg_backend_pid()"
        " AND (NOT :local_only OR datname = current_database())"
        " AND backend_start <= COALESCE(:cutoff, CAST('infinity' AS timestamptz))"
    )
    cutoff = db.scalar(text("SELECT clock_timestamp()")) if local_only else None
    params = {"role": role_name, "local_only": local_only, "cutoff": cutoff}
    for _ in range(20):
        db.execute(text("SELECT pg_terminate_backend(pid)" + matching), params)
        db.commit()
        remaining = db.scalar(text("SELECT count(*)" + matching), params)
        if not remaining:
            return
        time.sleep(0.1)
    raise RuntimeError(f"role {role_name} still has active sessions")


@contextmanager
def pause_channel_db_access(db: Session, channel_id: int):
    record = db.get(ChannelDbRole, channel_id)
    if record is None:
        yield
        return
    name = record.role_name
    role = _ident(name)
    if name != _role_name(db, channel_id):
        # Restrict only the current database when operating on legacy roles.
        schema = _ident(record.schema_name)
        disable = f"REVOKE USAGE ON SCHEMA {schema} FROM {role}"
        enable = f"GRANT USAGE ON SCHEMA {schema} TO {role}"
        local_only = True
    else:
        disable = f"ALTER ROLE {role} NOLOGIN"
        enable = f"ALTER ROLE {role} LOGIN"
        local_only = False
    db.execute(text(disable))
    db.commit()
    try:
        _stop_role_sessions(db, name, local_only=local_only)
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        # Delete drops the role or schema as part of the guarded update.
        if db.get(ChannelDbRole, channel_id, populate_existing=True) is not None:
            if local_only:
                _stop_role_sessions(db, name, local_only=True)
            db.execute(text(enable))
            db.commit()


def drop_channel_db(db: Session, channel: Channel) -> None:
    record = db.get(ChannelDbRole, channel.id)
    if record is None:
        return
    role = _ident(record.role_name)
    schema = _ident(record.schema_name)
    db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    if record.role_name == _role_name(db, channel.id):
        db.execute(text(f"DROP ROLE IF EXISTS {role}"))
