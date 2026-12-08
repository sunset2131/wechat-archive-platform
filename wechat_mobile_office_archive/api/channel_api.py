"""Read-only channel API (main port and optional per-channel listeners)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..archive.media import message_media_payloads, resolve_asset_path
from ..db.models import (
    Channel,
    ChannelSource,
    Conversation,
    MediaAsset,
    Message,
    MessageMedia,
    Account,
)
from ..db.session import get_db
from ..security import hash_token
from ..services.message_visibility import channel_message_condition, prepare_regex_query
from .message_filters import ArchiveFilters
from .schemas import MessageOut

router = APIRouter(prefix="/api/channel/v1")


def _channel_message_payloads(db: Session, channel: Channel, rows: list[Message]) -> list[dict]:
    media = message_media_payloads(db, [row.id for row in rows])
    result = []
    for row in rows:
        payload = MessageOut.model_validate(row).model_dump()
        payload.update(source_db=row.source_db, local_id=row.local_id)
        entries = media.get(row.id, [])
        for item in entries:
            item["url"] = f"/api/channel/v1/media/{item['id']}" if item.get("asset_id") else None
            item.pop("asset_id", None)
        thumbnail = next((item for item in entries if item.get("variant") == "thumbnail"), None)
        original = next((item for item in entries if item.get("variant") == "original"), None)
        if thumbnail and original:
            original["thumbnail_url"] = thumbnail.get("url")
        payload["media"] = entries
        result.append(payload)
    return result


def channel_from_token(
    db: Session = Depends(get_db),
    token: str | None = Header(default=None, alias="X-Channel-Token"),
) -> Channel:
    if not token:
        raise HTTPException(status_code=401, detail="channel token required")
    channel = db.scalar(
        select(Channel).where(Channel.api_token_hash == hash_token(token))
    )
    if channel is None:
        raise HTTPException(status_code=401, detail="invalid channel token")
    if not channel.share_main_port:
        raise HTTPException(status_code=403, detail="channel is not shared on the main port")
    return channel


@router.get("/health")
def health(
    request: Request,
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
    current = db.scalar(
        select(Channel).where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
        )
    )
    if current is None:
        raise HTTPException(status_code=401, detail="invalid channel token")
    return {"status": "ok", "channel_id": channel.id, "name": channel.name}


@router.get("/sources")
def sources(
    request: Request,
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
    rows = db.execute(
        select(ChannelSource.conversation_id, ChannelSource.last_known_name, Conversation.username)
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .join(
            Conversation,
            (Conversation.id == ChannelSource.conversation_id)
            & (Conversation.account_id == ChannelSource.account_id),
        )
        .where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
            ChannelSource.channel_id == channel.id,
        )
    ).all()
    return [
        {
            "conversation_id": row.conversation_id,
            "last_known_name": row.last_known_name,
            "username": row.username,
        }
        for row in rows
    ]


@router.get("/messages")
def messages(
    request: Request,
    conversation_id: int,
    filters: ArchiveFilters,
    before_id: int | None = None,
    before_time: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    prepare_regex_query(db, filters.content_regex, channel_id=channel.id)
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
    if before_time is not None and before_time.tzinfo is None:
        raise HTTPException(status_code=400, detail="before_time must include a timezone")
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
                Channel.id == channel.id,
                Channel.api_token_hash == token_hash,
                Channel.share_main_port.is_(True),
                ChannelSource.channel_id == channel.id,
                channel_message_condition(),
                Message.id == before_id,
                Message.conversation_id == conversation_id,
            )
        )
        if before_time is None:
            raise HTTPException(status_code=400, detail="invalid pagination cursor")
    if before_time is not None and before_id is None:
        raise HTTPException(status_code=400, detail="before_id is required with before_time")
    query = (
        select(Message)
        .join(
            ChannelSource,
            (ChannelSource.conversation_id == Message.conversation_id)
            & (ChannelSource.account_id == Message.account_id),
        )
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
            ChannelSource.channel_id == channel.id,
            channel_message_condition(),
            Message.conversation_id == conversation_id,
            *filters.conditions(),
        )
    )
    if before_id is not None and before_time is not None:
        query = query.where(
            (Message.create_time < before_time)
            | ((Message.create_time == before_time) & (Message.id < before_id))
        )
    elif before_id is not None:
        query = query.where(Message.id < before_id)
    rows = list(
        db.scalars(
            query.order_by(Message.create_time.desc(), Message.id.desc()).limit(limit + 1)
        )
    )
    has_more = len(rows) > limit
    rows = rows[:limit]
    rows.reverse()
    return {
        "messages": _channel_message_payloads(db, channel, rows),
        "has_more": has_more,
        "next_before_id": rows[0].id if has_more and rows else None,
        "next_before_time": (
            rows[0].create_time.isoformat() if has_more and rows else None
        ),
    }


@router.get("/media/{media_id}")
def channel_media(
    media_id: int,
    request: Request,
    channel: Channel = Depends(channel_from_token),
    db: Session = Depends(get_db),
):
    source_type = db.scalar(
        select(Account.source_type).where(Account.id == channel.account_id)
    )
    if source_type == "mobile_office":
        raise HTTPException(status_code=409, detail="media operations are unavailable for Mobile Office sources")
    prepare_regex_query(db, channel_id=channel.id)
    token_hash = hash_token(request.headers.get("x-channel-token", ""))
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
            Channel.id == channel.id,
            Channel.api_token_hash == token_hash,
            Channel.share_main_port.is_(True),
            ChannelSource.channel_id == channel.id,
            channel_message_condition(),
            MessageMedia.id == media_id,
        )
        .distinct()
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="media not found")
    path = resolve_asset_path(asset)
    if path is None:
        raise HTTPException(status_code=404, detail="media not found")
    etag = f'"{asset.sha256}"'
    headers = {
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-cache, must-revalidate",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(
        path,
        media_type=asset.mime_type,
        headers=headers,
    )
