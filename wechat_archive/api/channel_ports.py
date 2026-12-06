"""Dedicated read-only HTTP listeners for channel ports."""

from __future__ import annotations

import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from ..config import get_settings
from ..db.models import Channel, ChannelSource, Message
from ..db.session import session_scope
from ..logging import get_logger
from ..security import hash_token

logger = get_logger(__name__)


class _ExclusiveHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _message_payload(message: Message) -> dict:
    return {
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


class _ChannelHandler(BaseHTTPRequestHandler):
    channel_id: int

    server_version = "WeChatArchiveChannel/0.1"

    def log_message(self, fmt, *args):  # noqa: A003
        logger.debug("channel %s: " + fmt, self.channel_id, *args)

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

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
                if parsed.path == "/v1/messages":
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
                            "messages": [_message_payload(item) for item in rows],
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
        except Exception as exc:
            logger.warning("channel %s request failed: %s", self.channel_id, exc)
            self._send(500, {"detail": "internal error"})


class ChannelPortManager:
    def __init__(self) -> None:
        self.servers: dict[int, ThreadingHTTPServer] = {}
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        with session_scope() as db:
            channels = db.scalars(
                select(Channel).where(Channel.api_port.is_not(None))
            ).all()
            for channel in channels:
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
                    logger.warning(
                        "channel %s port %s unavailable: %s",
                        channel.id,
                        channel.api_port,
                        exc,
                    )
                    continue
                channel.api_status = "bound"
                channel.api_error = None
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
        self.servers.clear()
        self.threads.clear()
