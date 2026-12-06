"""Pydantic request/response models."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer


class LoginIn(BaseModel):
    username: str
    password: str


class ChannelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    slug: str | None = Field(default=None, max_length=128)
    account_id: int
    description: str = ""
    interval_minutes: int = Field(default=15, ge=1)
    window_start: time | None = None
    window_end: time | None = None
    weekdays: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5, 6, 7])
    timezone: str = "Asia/Shanghai"
    enabled: bool = False
    notify_override: bool = False
    share_main_port: bool = False
    conversation_ids: list[int] = Field(default_factory=list)
    api_port: int | None = Field(default=None, ge=1, le=65535)


class ChannelUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    interval_minutes: int | None = Field(default=None, ge=1)
    window_start: time | None = None
    window_end: time | None = None
    weekdays: list[int] | None = None
    timezone: str | None = None
    enabled: bool | None = None
    notify_override: bool | None = None
    share_main_port: bool | None = None
    conversation_ids: list[int] | None = None
    api_port: int | None = Field(default=None, ge=1, le=65535)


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
    source_count: int = 0


class ChannelCreated(ChannelOut):
    api_token: str
    db_role: str | None = None
    db_password: str | None = None


class ChannelRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    channel_id: int
    trigger_type: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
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

    @field_serializer("server_id")
    def _serialize_server_id(self, value: Decimal | None):
        return str(value) if value is not None else None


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
