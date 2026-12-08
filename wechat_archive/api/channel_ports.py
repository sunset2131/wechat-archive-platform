"""Dedicated read-only HTTP listeners for channel ports."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from ..archive.media import message_media_payloads, resolve_asset_path
from ..config import get_settings
from ..db.models import Account, Channel, ChannelSource, MediaAsset, Message, MessageMedia
from ..db.session import session_scope
from ..logging import get_logger
from ..security import hash_token
from ..services.message_visibility import (
    channel_message_condition,
    prepare_regex_query,
    regex_http_error,
)
from .message_filters import MessageFilters

logger = get_logger(__name__)

# Live listener state of this Web process.  Database api_status may be stale
# after a restart, so the management API reports the runtime facts as well.
_listener_lock = threading.Lock()
_listener_state_by_channel: dict[int, tuple[int, bool, str | None]] = {}


def record_listener_state(
    channel_id: int, port: int, *, bound: bool, error: str | None = None
) -> None:
    with _listener_lock:
        _listener_state_by_channel[channel_id] = (port, bound, error)


def clear_listener_state(channel_id: int) -> None:
    with _listener_lock:
        _listener_state_by_channel.pop(channel_id, None)


def get_listener_state(channel_id: int, port: int | None) -> tuple[bool, str | None]:
    if port is None:
        return False, None
    with _listener_lock:
        entry = _listener_state_by_channel.get(channel_id)
    if entry is None or entry[0] != port:
        return False, None
    return entry[1], entry[2]


def clear_removed_port_hints() -> None:
    """Resolve "restart required" hints for channels whose port was removed.

    A new Web process owns no such listener, so the hint is stale even when
    dedicated listeners are disabled for this instance.
    """
    with session_scope() as db:
        for channel in db.scalars(
            select(Channel).where(
                Channel.api_port.is_(None), Channel.api_status == "restart_required"
            )
        ).all():
            channel.api_status = "shared" if channel.share_main_port else "unbound"
            channel.api_error = None


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _message_payload(message: Message, db=None) -> dict:
    payload = {
        "id": message.id,
        "server_id": str(message.server_id) if message.server_id is not None else None,
        "create_time": message.create_time.isoformat(),
        "sender_username": message.sender_username,
        "sender_display_name": message.sender_display_name,
        "is_self": message.is_self,
        "msg_type": message.msg_type,
        "content_text": message.content_text,
        "content_json": message.content_json,
    }
    if db is not None:
        media = message_media_payloads(db, [message.id]).get(message.id, [])
        for item in media:
            item["url"] = f"/v1/media/{item['id']}" if item.get("asset_id") else None
            item.pop("asset_id", None)
        thumbnail = next((item for item in media if item.get("variant") == "thumbnail"), None)
        original = next((item for item in media if item.get("variant") == "original"), None)
        if thumbnail and original:
            original["thumbnail_url"] = thumbnail.get("url")
        payload["media"] = media
    return payload


class _ChannelHandler(BaseHTTPRequestHandler):
    channel_id: int

    server_version = "WeChatArchiveChannel/0.1"

    def log_message(self, fmt, *args):  # noqa: A003
        logger.debug("通道 %s：" + fmt, self.channel_id, *args)

    def log_request(self, code="-", size="-"):
        path = getattr(self, "path", "-").partition("?")[0]
        self.log_message('"%s %s %s" %s %s', self.command, path, self.request_version, code, size)

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_media(self, asset: MediaAsset) -> None:
        path = resolve_asset_path(asset)
        if path is None:
            self._send(404, {"detail": "media not found"})
            return
        etag = f'"{asset.sha256}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "private, no-cache, must-revalidate")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", asset.mime_type)
        self.send_header("Content-Length", str(asset.size_bytes))
        self.send_header("ETag", etag)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "private, no-cache, must-revalidate")
        self.end_headers()
        with path.open("rb") as media_file:
            shutil.copyfileobj(media_file, self.wfile)

    def _authorized(self) -> tuple[bool, str]:
        token = self.headers.get("X-Channel-Token", "")
        if not token:
            return False, ""
        with session_scope() as db:
            channel = db.get(Channel, self.channel_id)
            if channel is None or channel.api_token_hash != hash_token(token):
                return False, token
            return channel.api_port == self.server.server_address[1], token

    def do_GET(self):  # noqa: N802
        authorized, token = self._authorized()
        if not authorized:
            self._send(401, {"detail": "invalid channel token"})
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            with session_scope() as db:
                port = self.server.server_address[1]
                token_hash = hash_token(token)
                channel = db.scalar(
                    select(Channel).where(
                        Channel.id == self.channel_id,
                        Channel.api_token_hash == token_hash,
                        Channel.api_port == port,
                    )
                )
                if channel is None:
                    self._send(401, {"detail": "invalid channel token"})
                    return
                if parsed.path == "/v1/health":
                    self._send(200, {"status": "ok", "channel_id": self.channel_id})
                    return
                if parsed.path == "/v1/sources":
                    rows = db.scalars(
                        select(ChannelSource)
                        .join(Channel, Channel.id == ChannelSource.channel_id)
                        .where(
                            Channel.id == self.channel_id,
                            Channel.api_token_hash == token_hash,
                            Channel.api_port == port,
                            ChannelSource.channel_id == self.channel_id,
                        )
                    ).all()
                    self._send(
                        200,
                        {
                            "sources": [
                                {
                                    "conversation_id": row.conversation_id,
                                    "last_known_name": row.last_known_name,
                                }
                                for row in rows
                            ]
                        },
                    )
                    return
                media_match = re.fullmatch(r"/v1/media/(\d+)", parsed.path)
                if media_match:
                    source_type = db.scalar(
                        select(Account.source_type)
                        .join(Channel, Channel.account_id == Account.id)
                        .where(Channel.id == self.channel_id)
                    )
                    if source_type == "mobile_office":
                        self._send(409, {"detail": "media operations are unavailable for Mobile Office sources"})
                        return
                    prepare_regex_query(db, channel_id=self.channel_id)
                    media_id = int(media_match.group(1))
                    asset = db.execute(
                        select(MediaAsset)
                        .join(MessageMedia, MessageMedia.asset_id == MediaAsset.id)
                        .join(Message, Message.id == MessageMedia.message_id)
                        .join(
                            ChannelSource,
                            (ChannelSource.conversation_id == Message.conversation_id)
                            & (ChannelSource.account_id == Message.account_id),
                        )
                        .join(Channel, Channel.id == ChannelSource.channel_id)
                        .where(
                            Channel.id == self.channel_id,
                            Channel.api_token_hash == token_hash,
                            Channel.api_port == port,
                            channel_message_condition(),
                            ChannelSource.channel_id == self.channel_id,
                            MessageMedia.id == media_id,
                        )
                        .distinct()
                    ).scalar_one_or_none()
                    if asset is None:
                        self._send(404, {"detail": "media not found"})
                        return
                    self._send_media(asset)
                    return
                if parsed.path == "/v1/messages":
                    try:
                        filters = MessageFilters.model_validate({
                            name: query[name][0]
                            for name in MessageFilters.model_fields
                            if name in query
                        })
                    except ValidationError:
                        self._send(422, {"detail": "筛选参数无效，请核对正则表达式、消息类型和带时区的起止时间"})
                        return
                    prepare_regex_query(db, filters.content_regex, channel_id=self.channel_id)
                    try:
                        conversation_id = int(query.get("conversation_id", ["0"])[0])
                        before_id = query.get("before_id", [None])[0]
                        before_id = int(before_id) if before_id else None
                        before_time_raw = query.get("before_time", [None])[0]
                        before_time = None
                        if before_time_raw:
                            from datetime import datetime

                            before_time = datetime.fromisoformat(
                                before_time_raw.replace("Z", "+00:00")
                            )
                        limit = min(max(int(query.get("limit", ["50"])[0]), 1), 200)
                    except (TypeError, ValueError):
                        self._send(400, {"detail": "invalid query parameter"})
                        return
                    if before_time is not None and before_time.tzinfo is None:
                        self._send(400, {"detail": "before_time must include a timezone"})
                        return
                    if before_id is not None and before_time is None:
                        before_time = db.scalar(
                            select(Message.create_time)
                            .join(
                                ChannelSource,
                                (ChannelSource.conversation_id == Message.conversation_id)
                                & (ChannelSource.account_id == Message.account_id),
                            )
                            .join(Channel, Channel.id == ChannelSource.channel_id)
                            .where(
                                Channel.id == self.channel_id,
                                Channel.api_token_hash == token_hash,
                                Channel.api_port == port,
                                ChannelSource.channel_id == self.channel_id,
                                channel_message_condition(),
                                Message.id == before_id,
                                Message.conversation_id == conversation_id,
                            )
                        )
                        if before_time is None:
                            self._send(400, {"detail": "invalid pagination cursor"})
                            return
                    if before_time is not None and before_id is None:
                        self._send(400, {"detail": "before_id required with before_time"})
                        return
                    stmt = (
                        select(Message)
                        .join(
                            ChannelSource,
                            (ChannelSource.conversation_id == Message.conversation_id)
                            & (ChannelSource.account_id == Message.account_id),
                        )
                        .join(Channel, Channel.id == ChannelSource.channel_id)
                        .where(
                            Channel.id == self.channel_id,
                            Channel.api_token_hash == token_hash,
                            Channel.api_port == port,
                            ChannelSource.channel_id == self.channel_id,
                            Message.conversation_id == conversation_id,
                            channel_message_condition(),
                            *filters.conditions(),
                        )
                    )
                    if before_id is not None and before_time:
                        stmt = stmt.where(
                            (Message.create_time < before_time)
                            | (
                                (Message.create_time == before_time)
                                & (Message.id < before_id)
                            )
                        )
                    elif before_id is not None:
                        stmt = stmt.where(Message.id < before_id)
                    rows = list(
                        db.scalars(
                            stmt.order_by(
                                Message.create_time.desc(), Message.id.desc()
                            ).limit(limit + 1)
                        )
                    )
                    has_more = len(rows) > limit
                    rows = rows[:limit]
                    rows.reverse()
                    self._send(
                        200,
                        {
                            "messages": [_message_payload(item, db) for item in rows],
                            "has_more": has_more,
                            "next_before_id": rows[0].id if has_more and rows else None,
                            "next_before_time": (
                                rows[0].create_time.isoformat()
                                if has_more and rows
                                else None
                            ),
                        },
                    )
                    return
                self._send(404, {"detail": "not found"})
        except HTTPException as exc:
            self._send(exc.status_code, {"detail": exc.detail})
        except DBAPIError as exc:
            error = regex_http_error(exc)
            if error is not None:
                self._send(error.status_code, {"detail": error.detail})
            else:
                logger.warning("通道 %s 数据库请求失败", self.channel_id)
                self._send(500, {"detail": "数据库请求失败"})
        except Exception as exc:
            logger.warning("通道 %s 请求处理失败：%s", self.channel_id, exc)
            self._send(500, {"detail": "internal error"})


class ChannelPortManager:
    def __init__(self) -> None:
        self.servers: dict[int, ThreadingHTTPServer] = {}
        self.threads: list[threading.Thread] = []
        self.managed_ids: set[int] = set()

    def start(self) -> None:
        with session_scope() as db:
            channels = db.scalars(
                select(Channel).where(Channel.api_port.is_not(None))
            ).all()
            for channel in channels:
                self.managed_ids.add(channel.id)
                handler = type(
                    f"ChannelHandler{channel.id}",
                    (_ChannelHandler,),
                    {
                        "channel_id": channel.id,
                    },
                )
                try:
                    server = _ExclusiveHTTPServer(
                        (get_settings().channel_bind_host, channel.api_port), handler
                    )
                except OSError as exc:
                    channel.api_status = "conflict"
                    channel.api_error = str(exc)
                    record_listener_state(
                        channel.id,
                        channel.api_port,
                        bound=False,
                        error=str(exc),
                    )
                    logger.warning(
                        "通道 %s 的端口 %s 不可用：%s",
                        channel.id,
                        channel.api_port,
                        exc,
                    )
                    continue
                channel.api_status = "bound"
                channel.api_error = None
                record_listener_state(channel.id, channel.api_port, bound=True)
                self.servers[channel.id] = server
                thread = threading.Thread(
                    target=server.serve_forever,
                    name=f"channel-port-{channel.id}",
                    daemon=True,
                )
                thread.start()
                self.threads.append(thread)

    def stop(self) -> None:
        for server in self.servers.values():
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)
        for channel_id in self.managed_ids:
            clear_listener_state(channel_id)
        self.servers.clear()
        self.threads.clear()
        self.managed_ids.clear()
