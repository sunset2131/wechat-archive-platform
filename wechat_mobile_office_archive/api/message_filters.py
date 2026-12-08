"""Shared filters for authorized archive message queries."""

from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException
from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from ..db.models import Message


class MessageFilters(BaseModel):
    content_regex: str | None = Field(default=None, max_length=512)
    q: str | None = Field(default=None, max_length=200)
    sender_username: str | None = Field(default=None, max_length=255)
    base_type: int | None = Field(default=None, ge=0, le=2**31 - 1)
    start_time: AwareDatetime | None = None
    end_time: AwareDatetime | None = None

    @field_validator("q", "sender_username", "content_regex")
    @classmethod
    def reject_null_bytes(cls, value: str | None) -> str | None:
        if value is not None and "\0" in value:
            raise ValueError("筛选值包含无效字符")
        return value

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def iso_time(cls, value):
        if isinstance(value, str):
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)
        if value is not None and not isinstance(value, datetime):
            raise ValueError("请传入带时区的 ISO 8601 时间")
        return value

    @model_validator(mode="after")
    def check_time_range(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValueError("开始时间必须早于结束时间")
        return self

    def conditions(self):
        conditions = []
        if self.content_regex:
            conditions.append(Message.content_text.op("~*")(self.content_regex))
        if self.q and self.q.strip():
            escaped = self.q.strip().replace("/", "//").replace("%", "/%").replace("_", "/_")
            conditions.append(Message.content_text.ilike(f"%{escaped}%", escape="/"))
        if self.sender_username:
            conditions.append(Message.sender_username == self.sender_username)
        if self.base_type is not None:
            conditions.append(Message.base_type == self.base_type)
        if self.start_time is not None:
            conditions.append(Message.create_time >= self.start_time)
        if self.end_time is not None:
            conditions.append(Message.create_time < self.end_time)
        return conditions


def query_filters(
    content_regex: str | None = None,
    q: str | None = None,
    sender_username: str | None = None,
    base_type: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> MessageFilters:
    try:
        return MessageFilters(
            content_regex=content_regex,
            q=q,
            sender_username=sender_username,
            base_type=base_type,
            start_time=start_time,
            end_time=end_time,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail="筛选参数无效，请核对关键词、正则表达式长度、消息类型和带时区的起止时间",
        ) from exc


ArchiveFilters = Annotated[MessageFilters, Depends(query_filters)]
