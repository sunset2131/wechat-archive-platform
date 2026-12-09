"""PostgreSQL models for the archive platform."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    event,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Account(TimestampMixin, Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index(
            "ux_accounts_source_identity",
            "source_type",
            "source_identity",
            unique=True,
            postgresql_where=text("source_identity <> ''"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    wxid: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="wechat", server_default=text("'wechat'"), nullable=False)
    source_identity: Mapped[str] = mapped_column(String(255), default="", server_default=text("''"), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    db_dir: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_metadata_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


@event.listens_for(Account, "before_insert")
@event.listens_for(Account, "before_update")
def _ensure_account_identity(_mapper, _connection, account: Account) -> None:
    if not account.source_type:
        account.source_type = "wechat"
    if not account.source_identity:
        account.source_identity = f"wechat:{account.wxid}"


class Contact(TimestampMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (
        UniqueConstraint("account_id", "username", name="uq_contacts_account_username"),
        Index("ix_contacts_account_kind", "account_id", "kind"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    remark: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    nick_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="private", nullable=False)
    is_group: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    missing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("account_id", "username", name="uq_conversations_account_username"),
        UniqueConstraint("id", "account_id", name="uq_conversations_id_account"),
        Index("ix_conversations_account_last", "account_id", "last_message_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="private", nullable=False)
    is_group: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_message_preview: Mapped[str] = mapped_column(Text, default="", nullable=False)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_msg_local_id: Mapped[int | None] = mapped_column(BigInteger)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    missing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Channel(TimestampMixin, Base):
    __tablename__ = "channels"
    __table_args__ = (
        UniqueConstraint("id", "account_id", name="uq_channels_id_account"),
        CheckConstraint("interval_minutes >= 1", name="interval_minutes_min"),
        CheckConstraint(
            "NOT content_regex_enabled OR "
            "(content_regex IS NOT NULL AND btrim(content_regex) <> '')",
            name="channel_regex_enabled_requires_pattern",
        ),
        CheckConstraint(
            "api_port IS NULL OR (api_port >= 1 AND api_port <= 65535)",
            name="api_port_range",
        ),
        Index("ix_channels_due", "enabled", "next_run_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    interval_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    window_start: Mapped[time | None] = mapped_column(Time)
    window_end: Mapped[time | None] = mapped_column(Time)
    weekdays: Mapped[list[int]] = mapped_column(
        ARRAY(SmallInteger), default=lambda: [1, 2, 3, 4, 5, 6, 7], nullable=False
    )
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai", nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_inserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    whitelist_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    content_regex_enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    content_regex: Mapped[str | None] = mapped_column(String(512))
    visibility_version: Mapped[int] = mapped_column(
        Integer, default=1, server_default=text("1"), nullable=False
    )
    api_port: Mapped[int | None] = mapped_column(Integer, unique=True)
    api_status: Mapped[str] = mapped_column(String(20), default="unbound", nullable=False)
    api_error: Mapped[str | None] = mapped_column(Text)
    api_token_hash: Mapped[str | None] = mapped_column(String(128))
    notify_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    share_main_port: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ChannelSource(Base):
    __tablename__ = "channel_sources"
    __table_args__ = (
        UniqueConstraint("channel_id", "conversation_id", name="uq_channel_sources_channel_conversation"),
        ForeignKeyConstraint(
            ["channel_id", "account_id"],
            ["channels.id", "channels.account_id"],
            ondelete="CASCADE",
            name="fk_channel_sources_channel_account",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "account_id"],
            ["conversations.id", "conversations.account_id"],
            ondelete="CASCADE",
            name="fk_channel_sources_conversation_account",
        ),
        Index("ix_channel_sources_account", "account_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_known_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    missing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("server_id IS NULL OR server_id >= 0", name="server_id_non_negative"),
        CheckConstraint(
            "(server_id IS NOT NULL AND server_id > 0) OR "
            "(source_generation IS NOT NULL AND source_generation <> '')",
            name="source_generation_required",
        ),
        UniqueConstraint("id", "account_id", name="uq_messages_id_account"),
        ForeignKeyConstraint(
            ["conversation_id", "account_id"],
            ["conversations.id", "conversations.account_id"],
            ondelete="CASCADE",
            name="fk_messages_conversation_account",
        ),
        Index("ix_messages_conv_time", "conversation_id", "create_time", "id"),
        Index(
            "ux_messages_source_message_id",
            "account_id",
            "conversation_id",
            "source_message_id",
            unique=True,
            postgresql_where=text("source_message_id IS NOT NULL AND source_message_id <> ''"),
        ),
        Index("ix_messages_account_server", "account_id", "server_id"),
        Index(
            "ix_messages_source_lookup",
            "account_id",
            "source_db",
            "source_table",
            "source_generation",
            "local_id",
        ),
        Index(
            "ix_messages_content_trgm",
            "content_text",
            postgresql_using="gin",
            postgresql_ops={"content_text": "gin_trgm_ops"},
        ),
        Index(
            "ux_messages_server",
            "account_id",
            "conversation_id",
            "server_id",
            unique=True,
            postgresql_where=text("server_id IS NOT NULL AND server_id > 0"),
        ),
        Index(
            "ux_messages_source",
            "account_id",
            "source_db",
            "source_table",
            "source_generation",
            "local_id",
            unique=True,
            postgresql_where=text("server_id IS NULL OR server_id = 0"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    server_id: Mapped[Decimal | None] = mapped_column(Numeric(20, 0))
    source_db: Mapped[str] = mapped_column(String(128), nullable=False)
    source_table: Mapped[str] = mapped_column(String(64), nullable=False)
    source_generation: Mapped[str | None] = mapped_column(String(128))
    local_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_message_id: Mapped[str | None] = mapped_column(String(255))
    local_type: Mapped[int] = mapped_column(BigInteger, nullable=False)
    base_type: Mapped[int] = mapped_column(Integer, nullable=False)
    sub_type: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    create_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sort_seq: Mapped[int | None] = mapped_column(BigInteger)
    server_seq: Mapped[int | None] = mapped_column(BigInteger)
    sender_username: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    sender_display_name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    is_self: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    msg_type: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    content_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_json: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MessageSource(Base):
    __tablename__ = "message_sources"
    __table_args__ = (
        CheckConstraint("source_generation <> ''", name="source_generation_not_empty"),
        ForeignKeyConstraint(
            ["message_id", "account_id"],
            ["messages.id", "messages.account_id"],
            ondelete="CASCADE",
            name="fk_message_sources_message_account",
        ),
        UniqueConstraint(
            "account_id",
            "source_db",
            "source_table",
            "source_generation",
            "local_id",
            name="uq_message_sources_source",
        ),
        Index("ix_message_sources_message", "message_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_db: Mapped[str] = mapped_column(String(128), nullable=False)
    source_table: Mapped[str] = mapped_column(String(64), nullable=False)
    local_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_generation: Mapped[str] = mapped_column(String(128), default="", nullable=False)


class MessageRaw(Base):
    __tablename__ = "message_raw"

    message_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("messages.id", ondelete="CASCADE"),
        primary_key=True,
    )
    content_raw: Mapped[str] = mapped_column(Text, default="", nullable=False)
    content_encoding: Mapped[str] = mapped_column(String(16), default="text", nullable=False)
    source_meta: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_encoding: Mapped[str] = mapped_column(String(16), default="text", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MediaAsset(TimestampMixin, Base):
    __tablename__ = "media_assets"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)


class MessageMedia(Base):
    __tablename__ = "message_media"
    __table_args__ = (
        UniqueConstraint("message_id", "variant", name="uq_message_media_variant"),
        CheckConstraint(
            "variant IN ('original', 'thumbnail')", name="message_media_variant"
        ),
        CheckConstraint(
            "status IN ('available', 'thumbnail_only', 'not_downloaded', "
            "'needs_image_key', 'needs_ffmpeg', 'decode_failed', "
            "'unsupported_format', 'too_large')",
            name="message_media_status",
        ),
        CheckConstraint("source IN ('local', 'cdn')", name="message_media_source"),
        Index("ix_message_media_status_message", "status", "message_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("messages.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("media_assets.id", ondelete="RESTRICT")
    )
    variant: Mapped[str] = mapped_column(String(16), nullable=False, default="original")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    # "local" for files verified against the message source; "cdn" for vendor
    # CDN bytes that could not be matched to the message's original hash.
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="local", server_default=text("'local'")
    )
    error_summary: Mapped[str | None] = mapped_column(String(500))
    recovery_hint: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MediaBackfill(Base):
    __tablename__ = "media_backfills"
    __table_args__ = (
        Index(
            "ux_media_backfills_one_active",
            text("(true)"),
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        Index("ix_media_backfills_channel", "channel_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    total_messages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_messages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint_message_id: Mapped[int | None] = mapped_column(BigInteger)
    status_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    retry_failed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    whitelist_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    error: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MediaWarmupJob(Base):
    __tablename__ = "media_warmup_jobs"
    __table_args__ = (
        Index(
            "ux_media_warmup_jobs_one_active",
            text("(true)"),
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
        Index("ix_media_warmup_jobs_channel", "channel_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[str] = mapped_column(String(16), nullable=False, default="sweep")
    minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    pending_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_remaining: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    decoded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stop_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    worker_id: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_pass_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ChannelRun(Base):
    __tablename__ = "channel_runs"
    __table_args__ = (
        Index("ix_channel_runs_channel_started", "channel_id", "started_at"),
        Index("ix_channel_runs_status", "status"),
        Index(
            "ux_channel_runs_active",
            "channel_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    trigger_type: Mapped[str] = mapped_column(String(16), nullable=False)
    collection_batch_id: Mapped[str | None] = mapped_column(String(32))
    collection_batch_size: Mapped[int | None] = mapped_column(SmallInteger)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    conversations_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    messages_seen: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    messages_inserted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    messages_skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    messages_in_scope: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    log_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(128))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    whitelist_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class RunLog(Base):
    __tablename__ = "run_logs"
    __table_args__ = (Index("ix_run_logs_run_ts", "run_id", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channel_runs.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    level: Mapped[str] = mapped_column(String(16), default="INFO", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)


class SyncCursor(Base):
    __tablename__ = "sync_cursors"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "source_db", "source_table", name="uq_sync_cursors_source"
        ),
        ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            ondelete="CASCADE",
            name="fk_sync_cursors_account",
        ),
        ForeignKeyConstraint(
            ["conversation_id", "account_id"],
            ["conversations.id", "conversations.account_id"],
            ondelete="CASCADE",
            name="fk_sync_cursors_conversation_account",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    conversation_id: Mapped[int | None] = mapped_column(BigInteger)
    source_db: Mapped[str] = mapped_column(String(128), nullable=False)
    source_table: Mapped[str] = mapped_column(String(64), nullable=False)
    last_local_id: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    last_source_message_id: Mapped[str | None] = mapped_column(String(255))
    last_create_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_generation: Mapped[str | None] = mapped_column(String(128))
    table_generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    table_fingerprint: Mapped[str | None] = mapped_column(String(128))
    reconcile_status: Mapped[str] = mapped_column(String(20), default="idle", nullable=False)
    old_range_count: Mapped[int | None] = mapped_column(BigInteger)
    reconcile_local_id: Mapped[int | None] = mapped_column(BigInteger)
    last_full_reconcile_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SourceShard(Base):
    __tablename__ = "source_shards"
    __table_args__ = (
        UniqueConstraint("account_id", "source_db", name="uq_source_shards_account_db"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_db: Mapped[str] = mapped_column(String(128), nullable=False)
    generation: Mapped[str | None] = mapped_column(String(128))
    size: Mapped[int | None] = mapped_column(BigInteger)
    mtime_ns: Mapped[int | None] = mapped_column(BigInteger)
    file_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(20), default="present", nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ChannelDbRole(Base):
    __tablename__ = "channel_db_roles"

    channel_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("channels.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    schema_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class NotificationSettings(Base):
    __tablename__ = "notification_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    smtp_host: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, default=587, nullable=False)
    smtp_tls: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    smtp_username: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_password_encrypted: Mapped[str | None] = mapped_column(Text)
    from_address: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    recipients: Mapped[str] = mapped_column(Text, default="", nullable=False)
    failure_threshold: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    notify_on: Mapped[list[str]] = mapped_column(
        ARRAY(String), default=lambda: ["failed", "partial"], nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class NotificationEvent(Base):
    __tablename__ = "notification_events"
    __table_args__ = (Index("ix_notification_events_channel", "channel_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    channel_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="SET NULL")
    )
    run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("channel_runs.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    recipients: Mapped[str] = mapped_column(Text, default="", nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    channel_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE")
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    configured_password_hash: Mapped[str | None] = mapped_column(String(255))
    session_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChannelFavorite(Base):
    __tablename__ = "channel_favorites"
    __table_args__ = (Index("ix_channel_favorites_channel_id", "channel_id"),)

    admin_user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admin_users.id", ondelete="CASCADE"), primary_key=True
    )
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
