"""Pydantic request/response models."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_serializer,
)


def _wall_time(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("window times must be local times without a UTC offset")
    return value


WallTime = Annotated[time, AfterValidator(_wall_time)]
Weekday = Annotated[int, Field(ge=1, le=7)]


def _regex_text(value: str) -> str:
    if "\0" in value:
        raise ValueError("正则表达式包含无效字符")
    return value


RegexText = Annotated[str, Field(max_length=512), AfterValidator(_regex_text)]


class LoginIn(BaseModel):
    username: str
    password: str


class AdminPasswordChangeIn(BaseModel):
    current_password: SecretStr
    new_password: SecretStr


class ChannelCreate(BaseModel):
    content_regex_enabled: bool = False
    content_regex: RegexText | None = None
    name: str = Field(min_length=1, max_length=128)
    slug: str | None = Field(default=None, max_length=128)
    account_id: int
    description: str = ""
    interval_minutes: int = Field(default=15, ge=1)
    window_start: WallTime | None = None
    window_end: WallTime | None = None
    weekdays: list[Weekday] = Field(default_factory=lambda: [1, 2, 3, 4, 5, 6, 7])
    timezone: str = "Asia/Shanghai"
    enabled: bool = False
    notify_override: bool = False
    share_main_port: bool = True
    conversation_ids: list[int] = Field(default_factory=list)
    api_port: int | None = Field(default=None, ge=1, le=65535)
    api_auto_port: bool = False


class ChannelUpdate(BaseModel):
    content_regex_enabled: bool | None = None
    content_regex: RegexText | None = None
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    interval_minutes: int | None = Field(default=None, ge=1)
    window_start: WallTime | None = None
    window_end: WallTime | None = None
    weekdays: list[Weekday] | None = None
    timezone: str | None = None
    enabled: bool | None = None
    notify_override: bool | None = None
    share_main_port: bool | None = None
    conversation_ids: list[int] | None = None
    api_port: int | None = Field(default=None, ge=1, le=65535)
    api_auto_port: bool = False


class ChannelApiAccess(BaseModel):
    share_main_port: bool
    main_port_ready: bool
    main_port_path: str = "/api/channel/v1"
    main_port_base: str | None = None
    main_port_uses_current_origin: bool = False
    dedicated_enabled: bool
    dedicated_port: int | None = None
    dedicated_state: str
    dedicated_base_url: str | None = None
    dedicated_host_is_placeholder: bool = False
    bind_host: str = "127.0.0.1"
    loopback_only: bool = False
    restart_required: bool = False
    restart_hint: str | None = None
    error: str | None = None


class ChannelDbAccess(BaseModel):
    role: str | None = None
    schema_name: str
    views: list[str] = Field(
        default_factory=lambda: ["v_messages", "v_sources", "v_message_media"]
    )


class ChannelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    description: str
    account_id: int
    enabled: bool
    interval_minutes: int
    window_start: time | None
    window_end: time | None
    weekdays: list[int]
    timezone: str
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    last_seen: int
    last_inserted: int
    consecutive_failures: int
    api_port: int | None
    api_status: str
    api_error: str | None
    share_main_port: bool = False
    whitelist_version: int
    content_regex_enabled: bool = False
    content_regex: str | None = None
    visibility_version: int = 1
    source_count: int = 0
    is_favorite: bool = False
    api_access: ChannelApiAccess | None = None
    db_access: ChannelDbAccess | None = None


class ChannelFavoriteOut(BaseModel):
    is_favorite: bool


class ChannelCreated(ChannelOut):
    api_token: str
    db_role: str | None = None
    db_password: str | None = None


class ChannelRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    channel_id: int
    trigger_type: str
    collection_batch_id: str | None = None
    collection_batch_size: int | None = None
    scheduled_for: datetime | None = None
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    duration_ms: int | None
    conversations_total: int
    messages_seen: int
    messages_inserted: int
    messages_skipped: int
    messages_in_scope: int
    error: str | None
    log_count: int


class RunLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    ts: datetime
    level: str
    message: str
    context: dict[str, Any]


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    server_id: Decimal | None
    create_time: datetime
    sender_username: str
    sender_display_name: str
    is_self: bool
    msg_type: str
    content_text: str
    content_json: dict[str, Any]
    media: list["MessageMediaOut"] = Field(default_factory=list)

    @field_serializer("server_id")
    def _serialize_server_id(self, value: Decimal | None):
        return str(value) if value is not None else None


class MessageMediaOut(BaseModel):
    id: int
    kind: str = "image"
    variant: str
    status: str
    source: Literal["local", "cdn"] = "local"
    mime_type: str | None = None
    size_bytes: int | None = None
    width: int | None = None
    height: int | None = None
    sha256: str | None = None
    url: str | None = None
    thumbnail_url: str | None = None
    error_summary: str | None = None
    recovery_hint: str | None = None


MessageOut.model_rebuild()


class MediaBackfillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    channel_id: int
    status: str
    total_messages: int
    processed_messages: int
    checkpoint_message_id: int | None
    status_counts: dict[str, int]
    error: str | None
    started_at: datetime | None
    paused_at: datetime | None
    finished_at: datetime | None
    updated_at: datetime
    created_at: datetime


class MediaBackfillIn(BaseModel):
    retry_failed: bool = False


class MediaWarmupGroupOut(BaseModel):
    conversation: str
    username: str
    month: str
    count: int


class MediaWarmupJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    channel_id: int
    mode: str
    minutes: int
    status: str
    pending_total: int
    pending_remaining: int
    matched: int
    scanned: int
    decoded: int
    stop_requested: bool
    error: str | None
    started_at: datetime | None
    next_pass_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MediaWarmupPlanOut(BaseModel):
    pending_total: int
    groups: list[MediaWarmupGroupOut]
    job: MediaWarmupJobOut | None


class MediaWarmupStartIn(BaseModel):
    mode: Literal["sweep", "watch"] = "sweep"
    minutes: int = Field(default=15, ge=1, le=240)


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    remark: str
    nick_name: str
    display_name: str
    kind: str
    is_group: bool
    missing_at: datetime | None


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    display_name: str
    kind: str
    is_group: bool
    last_message_at: datetime | None
    last_message_preview: str
    unread_count: int
    missing_at: datetime | None


class NotificationSettingsIn(BaseModel):
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_tls: bool = True
    smtp_username: str = ""
    smtp_password: str | None = None
    from_address: str = ""
    recipients: str = ""
    failure_threshold: int = 3
    cooldown_minutes: int = 60
    notify_on: list[str] = ["failed", "partial"]


class NotificationSettingsOut(BaseModel):
    enabled: bool
    smtp_host: str
    smtp_port: int
    smtp_tls: bool
    smtp_username: str
    has_password: bool
    from_address: str
    recipients: str
    failure_threshold: int
    cooldown_minutes: int
    notify_on: list[str]


class SnapshotPolicyIn(BaseModel):
    allow_partial_snapshot: bool


class SnapshotPolicyOut(BaseModel):
    allow_partial_snapshot: bool


class ApiTokenIn(BaseModel):
    name: str
    scopes: list[str] = ["read"]
    channel_id: int | None = None


class ApiTokenOut(BaseModel):
    id: int
    name: str
    scopes: list[str]
    channel_id: int | None
    last_used_at: datetime | None
    expires_at: datetime | None
    created_at: datetime
