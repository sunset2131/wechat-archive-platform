"""Bounded, on-demand downloads from the current channel whitelist."""

from __future__ import annotations

import csv
import json
import tempfile
from html import escape
from threading import BoundedSemaphore
from typing import Annotated, BinaryIO, Literal
from zipfile import ZIP_STORED, ZipFile

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..archive.media import resolve_asset_path
from ..db.models import (
    AdminUser,
    Channel,
    ChannelSource,
    Conversation,
    MediaAsset,
    Message,
    MessageMedia,
)
from ..db.session import get_db
from ..services.message_visibility import channel_message_condition, prepare_regex_query
from .message_filters import MessageFilters
from .security import require_admin

router = APIRouter(prefix="/api/v1/channels/{channel_id}/exports")
ROW_LIMIT = 10_000
DATA_BYTE_LIMIT = 32 * 1024 * 1024
IMAGE_BYTE_LIMIT = 500 * 1024 * 1024
CHUNK_SIZE = 256 * 1024
DOWNLOAD_SLOTS = BoundedSemaphore(2)
IMAGE_EXTENSIONS = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
    "image/webp": ".webp", "image/bmp": ".bmp",
}
CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "json": "application/json",
    "html": "text/html; charset=utf-8",
}
EXPORT_COLUMNS = (
    "message_id", "conversation_id", "conversation_name", "create_time",
    "sender_username", "sender_display_name", "is_self", "base_type", "msg_type",
    "content_text", "media",
)
DISPLAY_COLUMNS = ("create_time", "conversation_name", "sender_display_name", "msg_type", "content_text")
DISPLAY_HEADINGS = ("时间", "会话", "发送者", "类型", "消息")


ConversationId = Annotated[int, Field(gt=0, le=2**63 - 1)]


class ExportRequest(MessageFilters):
    conversation_ids: list[ConversationId] = Field(min_length=1, max_length=100)
    format: Literal["csv", "json", "html"]
    include_images: bool = False


class ExportPreview(BaseModel):
    message_count: int
    row_limit: int
    over_limit: bool


class BoundedText:
    def __init__(self, file: BinaryIO):
        self.file = file
        self.size = 0

    def write(self, value: str) -> int:
        data = value.encode("utf-8")
        self.size += len(data)
        if self.size > DATA_BYTE_LIMIT:
            raise HTTPException(413, "导出内容过大，请缩小范围")
        self.file.write(data)
        return len(value)


def _scope(db: Session, channel_id: int, request: ExportRequest):
    prepare_regex_query(db, request.content_regex, channel_id=channel_id)
    version = db.execute(select(Channel.whitelist_version, Channel.visibility_version).where(Channel.id == channel_id)).one_or_none()
    if version is None:
        raise HTTPException(404, "未找到通道")
    selected = set(request.conversation_ids)
    sources = set(db.scalars(select(ChannelSource.conversation_id).where(
        ChannelSource.channel_id == channel_id,
        ChannelSource.conversation_id.in_(selected),
    )))
    if selected != sources:
        raise HTTPException(403, "至少一个会话不在当前通道白名单内")
    return version, (
        select(
            Message.id.label("message_id"), Message.conversation_id,
            Conversation.display_name.label("conversation_name"), Message.create_time,
            Message.sender_username, Message.sender_display_name, Message.is_self,
            Message.base_type, Message.msg_type, Message.content_text,
        )
        .select_from(Message)
        .join(ChannelSource, (
            (ChannelSource.account_id == Message.account_id)
            & (ChannelSource.conversation_id == Message.conversation_id)
        ))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .join(Channel, Channel.id == ChannelSource.channel_id)
        .where(
            ChannelSource.channel_id == channel_id,
            Message.conversation_id.in_(selected),
            channel_message_condition(),
            *request.conditions(),
        )
    )


def _count(db: Session, statement) -> int:
    bounded = statement.with_only_columns(Message.id).limit(ROW_LIMIT + 1).subquery()
    return int(db.scalar(select(func.count()).select_from(bounded)) or 0)


def _csv_value(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


class ExportWriter:
    def __init__(self, file: BinaryIO, format: str):
        self.format = format
        self.output = BoundedText(file)
        self.rows = 0
        if format == "csv":
            self.output.write("\ufeff")
            self.csv = csv.writer(self.output)
            self.csv.writerow(EXPORT_COLUMNS)
        elif format == "json":
            self.output.write("[")
        else:
            self.output.write(
                '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, initial-scale=1">'
                '<title>微信归档导出</title><style>table{border-collapse:collapse}'
                'td,th{padding:.5rem;border:1px solid #bbb;vertical-align:top}'
                'td:last-child{white-space:pre-wrap;overflow-wrap:anywhere}'
                'img{max-width:min(70vw,40rem);height:auto}</style>'
                '<h1>微信归档导出</h1><table><thead><tr>'
                + "".join(f"<th>{title}</th>" for title in DISPLAY_HEADINGS)
                + "</tr></thead><tbody>"
            )

    def append(self, row: dict) -> None:
        if self.rows == ROW_LIMIT:
            raise HTTPException(413, "消息条数超限，请缩小范围")
        if self.format == "csv":
            values = {**row, "media": json.dumps(row["media"], ensure_ascii=False)}
            self.csv.writerow(_csv_value(values[key]) for key in EXPORT_COLUMNS)
        elif self.format == "json":
            if self.rows:
                self.output.write(",")
            self.output.write(json.dumps(row, ensure_ascii=False))
        else:
            cells = [escape(str(row[name])) for name in DISPLAY_COLUMNS]
            for media in row["media"]:
                if media.get("file"):
                    cells[-1] += f'<br><img loading="lazy" src="{escape(media["file"], quote=True)}" alt="归档原图">'
                else:
                    cells[-1] += f'<br>（图片状态：{escape(media["status"])}）'
            self.output.write("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
        self.rows += 1

    def finish(self) -> None:
        if self.format == "json":
            self.output.write("]\n")
        elif self.format == "html":
            self.output.write("</tbody></table></html>\n")


class ImageBundle:
    def __init__(self, archive: ZipFile):
        self.archive = archive
        self.total_bytes = 0
        self.files: dict[int, str | None] = {}
        self.manifest: list[dict] = []

    def add_original(self, asset: MediaAsset) -> str | None:
        if asset.id in self.files:
            return self.files[asset.id]
        ext = IMAGE_EXTENSIONS.get(asset.mime_type)
        path = resolve_asset_path(asset) if ext else None
        if path is None:
            self.files[asset.id] = None
            return None
        if self.total_bytes + asset.size_bytes > IMAGE_BYTE_LIMIT:
            raise HTTPException(413, "原图总大小超限，请缩小范围")
        try:
            source = path.open("rb")
        except OSError:
            self.files[asset.id] = None
            return None
        name = f"images/{asset.id}{ext}"
        with source, self.archive.open(name, "w") as output:
            remaining = asset.size_bytes
            while chunk := source.read(min(CHUNK_SIZE, remaining + 1)):
                if len(chunk) > remaining:
                    raise HTTPException(409, "归档图片在导出期间发生变化，请重试")
                output.write(chunk)
                remaining -= len(chunk)
            if remaining:
                raise HTTPException(409, "归档图片在导出期间发生变化，请重试")
        self.total_bytes += asset.size_bytes
        self.files[asset.id] = name
        return name


def _media_by_message(db: Session, message_ids: list[int]):
    by_id: dict[int, list] = {}
    results = db.execute(
        select(MessageMedia.message_id, MessageMedia.variant, MessageMedia.status, MediaAsset)
        .outerjoin(MediaAsset, MediaAsset.id == MessageMedia.asset_id)
        .where(MessageMedia.message_id.in_(message_ids))
        .order_by(MessageMedia.message_id, MessageMedia.variant)
    )
    for message_id, variant, status, asset in results:
        by_id.setdefault(message_id, []).append((variant, status, asset))
    return by_id


def _write_export(db: Session, statement, format: str, file: BinaryIO, bundle: ImageBundle | None):
    writer = ExportWriter(file, format)
    result = db.execute(
        statement.order_by(Message.create_time, Message.id)
        .limit(ROW_LIMIT + 1).execution_options(yield_per=200)
    )
    try:
        for batch in result.mappings().partitions():
            image_ids = [row["message_id"] for row in batch if row["base_type"] == 3]
            media_rows = _media_by_message(db, image_ids) if image_ids else {}
            for source_row in batch:
                row = dict(source_row)
                row["create_time"] = row["create_time"].isoformat()
                row["media"] = []
                message_id = row["message_id"]
                for variant, status, asset in media_rows.get(message_id, []):
                    item = {"variant": variant, "status": status}
                    if bundle and variant == "original" and status == "available":
                        path = bundle.add_original(asset) if asset else None
                        if path:
                            item["file"] = path
                        else:
                            item["status"] = "file_unavailable"
                    row["media"].append(item)
                if row["base_type"] == 3 and not any(
                    entry["variant"] == "original" for entry in row["media"]
                ):
                    row["media"].insert(0, {"variant": "original", "status": "not_archived"})
                if bundle:
                    bundle.manifest.extend({"message_id": message_id, **item} for item in row["media"])
                writer.append(row)
    finally:
        result.close()
    writer.finish()


def _write_bundle(db: Session, statement, format: str, file: BinaryIO) -> None:
    with ZipFile(file, "w", ZIP_STORED) as archive, tempfile.TemporaryFile() as data_file:
        bundle = ImageBundle(archive)
        _write_export(db, statement, format, data_file, bundle)
        data_file.seek(0)
        with archive.open(f"messages.{format}", "w") as payload:
            while chunk := data_file.read(CHUNK_SIZE):
                payload.write(chunk)
        archive.writestr("media-manifest.json", json.dumps(bundle.manifest, ensure_ascii=False))


class ExportDownload(StreamingResponse):
    def __init__(self, file: BinaryIO, **kwargs):
        self.file = file
        super().__init__(iter(lambda: file.read(CHUNK_SIZE), b""), **kwargs)

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            try:
                self.file.close()
            finally:
                DOWNLOAD_SLOTS.release()


@router.post("/preview", response_model=ExportPreview)
def preview_export(
    channel_id: int, request: ExportRequest,
    db: Session = Depends(get_db), _=Depends(require_admin),
):
    _, statement = _scope(db, channel_id, request)
    count = _count(db, statement)
    return ExportPreview(message_count=count, row_limit=ROW_LIMIT, over_limit=count > ROW_LIMIT)


@router.post("/download")
def download_export(
    channel_id: int, request: ExportRequest,
    db: Session = Depends(get_db), admin: AdminUser = Depends(require_admin),
):
    version, statement = _scope(db, channel_id, request)
    if _count(db, statement) > ROW_LIMIT:
        raise HTTPException(413, "消息条数超限，请缩小范围")
    admin_id, session_version = admin.id, admin.session_version
    if not DOWNLOAD_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "当前导出较多，请稍后重试")
    file = None
    try:
        file = tempfile.TemporaryFile()
        if request.include_images:
            _write_bundle(db, statement, request.format, file)
            extension, content_type = "zip", "application/zip"
        else:
            _write_export(db, statement, request.format, file, None)
            extension, content_type = request.format, CONTENT_TYPES[request.format]

        current_version, _ = _scope(db, channel_id, request)
        if version != current_version:
            raise HTTPException(409, "通道白名单或正则规则已变化，请重新选择导出范围")
        if db.scalar(select(AdminUser.session_version).where(AdminUser.id == admin_id)) != session_version:
            raise HTTPException(401, "登录状态已变化，请重新登录")
        db.commit()

        size = file.tell()
        file.seek(0)
        return ExportDownload(
            file,
            media_type=content_type,
            headers={
                "Content-Disposition": f'attachment; filename="wechat-channel-{channel_id}.{extension}"',
                "Content-Length": str(size),
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except BaseException:
        try:
            if file is not None:
                file.close()
        finally:
            DOWNLOAD_SLOTS.release()
        raise
