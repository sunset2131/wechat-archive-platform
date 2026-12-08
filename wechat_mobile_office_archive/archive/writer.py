"""Idempotent message archive writes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..collector.reader import RawMessage
from ..db.models import Message, MessageRaw, MessageSource


class SourceConflict(RuntimeError):
    """A source key is already bound to a different archived message."""


@dataclass
class WriteResult:
    status: str  # inserted / existing / updated / renumbered / merged / conflict
    message_id: int
    content_updated: bool = False


def _positive_server_id(value: int | None) -> int | None:
    if value is None or value <= 0:
        return None
    return value


def _as_datetime(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


def _source_conditions(account_id: int, raw: RawMessage):
    return (
        MessageSource.account_id == account_id,
        MessageSource.source_db == raw.source_db,
        MessageSource.source_table == raw.source_table,
        MessageSource.source_generation == raw.source_generation,
        MessageSource.local_id == raw.local_id,
    )


def _find_by_server(
    db: Session, account_id: int, conversation_id: int, server_id: int | None
) -> Message | None:
    if server_id is None:
        return None
    return db.scalar(
        select(Message).where(
            Message.account_id == account_id,
            Message.conversation_id == conversation_id,
            Message.server_id == Decimal(server_id),
        )
    )


def _find_by_source(db: Session, account_id: int, raw: RawMessage) -> Message | None:
    """Check the source alias map first, then the primary source columns."""
    mapping = db.scalar(select(MessageSource).where(*_source_conditions(account_id, raw)))
    if mapping is not None:
        return db.get(Message, mapping.message_id)
    return db.scalar(
        select(Message).where(
            Message.account_id == account_id,
            Message.source_db == raw.source_db,
            Message.source_table == raw.source_table,
            Message.source_generation == raw.source_generation,
            Message.local_id == raw.local_id,
        )
    )


def _find_by_external_id(
    db: Session, account_id: int, conversation_id: int, raw: RawMessage
) -> Message | None:
    if not raw.source_message_id:
        return None
    return db.scalar(
        select(Message).where(
            Message.account_id == account_id,
            Message.conversation_id == conversation_id,
            Message.source_message_id == raw.source_message_id,
        )
    )


def _apply_content_fields(message: Message, raw: RawMessage) -> None:
    message.local_type = raw.local_type
    message.base_type = raw.base_type
    message.sub_type = raw.sub_type
    message.create_time = _as_datetime(raw.create_time)
    message.sort_seq = raw.sort_seq
    message.server_seq = raw.server_seq
    message.sender_username = raw.sender_username
    message.sender_display_name = raw.sender_display_name
    message.is_self = raw.is_self
    message.msg_type = raw.msg_type
    message.content_text = raw.content_text
    message.content_json = raw.content_json
    message.content_hash = raw.content_hash
    if raw.source_message_id is not None:
        message.source_message_id = raw.source_message_id
    message.edited_at = datetime.now(timezone.utc)


def _upsert_raw(db: Session, message_id: int, raw: RawMessage) -> None:
    row = db.get(MessageRaw, message_id)
    if row is None:
        db.add(
            MessageRaw(
                message_id=message_id,
                content_raw=raw.content_raw,
                content_encoding=raw.content_raw_encoding,
                source_meta=raw.source_meta,
                source_encoding=raw.source_meta_encoding,
            )
        )
        db.flush()
    else:
        row.content_raw = raw.content_raw
        row.content_encoding = raw.content_raw_encoding
        row.source_meta = raw.source_meta
        row.source_encoding = raw.source_meta_encoding


def _ensure_source(db: Session, message_id: int, account_id: int, raw: RawMessage) -> None:
    if not raw.source_generation:
        raise SourceConflict("source_generation is required")
    mapping = db.scalar(select(MessageSource).where(*_source_conditions(account_id, raw)))
    if mapping is not None:
        if mapping.message_id != message_id:
            raise SourceConflict(
                f"source {raw.source_db}/{raw.source_table}/{raw.local_id} "
                f"already belongs to message {mapping.message_id}"
            )
        return
    db.execute(
        insert(MessageSource)
        .values(
            message_id=message_id,
            account_id=account_id,
            source_db=raw.source_db,
            source_table=raw.source_table,
            local_id=raw.local_id,
            source_generation=raw.source_generation,
        )
        .on_conflict_do_nothing(
            index_elements=[
                "account_id",
                "source_db",
                "source_table",
                "source_generation",
                "local_id",
            ]
        )
    )
    db.flush()
    mapping = db.scalar(select(MessageSource).where(*_source_conditions(account_id, raw)))
    if mapping is None or mapping.message_id != message_id:
        raise SourceConflict(
            f"source {raw.source_db}/{raw.source_table}/{raw.local_id} "
            "could not be bound to the archived message"
        )


def _new_message(account_id: int, conversation_id: int, raw: RawMessage) -> Message:
    server_id = _positive_server_id(raw.server_id)
    return Message(
        account_id=account_id,
        conversation_id=conversation_id,
        server_id=Decimal(server_id) if server_id is not None else None,
        source_db=raw.source_db,
        source_table=raw.source_table,
        source_generation=raw.source_generation or None,
        local_id=raw.local_id,
        local_type=raw.local_type,
        base_type=raw.base_type,
        sub_type=raw.sub_type,
        create_time=_as_datetime(raw.create_time),
        sort_seq=raw.sort_seq,
        server_seq=raw.server_seq,
        sender_username=raw.sender_username,
        sender_display_name=raw.sender_display_name,
        is_self=raw.is_self,
        msg_type=raw.msg_type,
        content_text=raw.content_text,
        content_json=raw.content_json,
        content_hash=raw.content_hash,
        source_message_id=raw.source_message_id,
    )


def _same_content(message: Message, raw: RawMessage) -> bool:
    if message.content_hash != raw.content_hash:
        return False
    if raw.msg_type == "引用回复":
        # The source hash is unchanged when only the quote presentation is re-parsed.
        return (
            message.msg_type == raw.msg_type
            and message.content_text == raw.content_text
            and message.content_json == raw.content_json
        )
    return True


def _update_if_changed(message: Message, raw: RawMessage) -> bool:
    if _same_content(message, raw):
        return False
    _apply_content_fields(message, raw)
    return True


def _merge_zero_into_primary(
    db: Session, primary: Message, duplicate: Message, raw: RawMessage
) -> None:
    if duplicate.server_id is not None and int(duplicate.server_id) > 0:
        raise SourceConflict(
            f"refusing to merge positive server_id {duplicate.server_id} "
            f"into message {primary.id}"
        )
    db.execute(
        MessageSource.__table__.update()
        .where(MessageSource.message_id == duplicate.id)
        .values(message_id=primary.id)
    )
    _update_if_changed(primary, raw)
    db.delete(duplicate)
    db.flush()


def upsert_message(
    db: Session,
    account_id: int,
    conversation_id: int,
    raw: RawMessage,
) -> WriteResult:
    """Insert or update one raw message; caller owns the transaction."""
    if _positive_server_id(raw.server_id) is None and not raw.source_generation:
        raise ValueError("zero server_id requires source_generation")

    server_id = _positive_server_id(raw.server_id)
    server_row = _find_by_server(db, account_id, conversation_id, server_id)
    source_row = _find_by_source(db, account_id, raw)
    external_row = _find_by_external_id(db, account_id, conversation_id, raw)

    if external_row is not None:
        if source_row is not None and source_row.id != external_row.id:
            return WriteResult("conflict", source_row.id)
        if not _same_content(external_row, raw):
            return WriteResult("conflict", external_row.id)
        _upsert_raw(db, external_row.id, raw)
        _ensure_source(db, external_row.id, account_id, raw)
        return WriteResult("existing", external_row.id)

    if server_row is not None and source_row is not None and server_row.id != source_row.id:
        if source_row.server_id is not None and int(source_row.server_id) > 0:
            return WriteResult("conflict", source_row.id)
        _merge_zero_into_primary(db, server_row, source_row, raw)
        _upsert_raw(db, server_row.id, raw)
        _ensure_source(db, server_row.id, account_id, raw)
        return WriteResult("merged", server_row.id, content_updated=True)

    if server_row is not None:
        if source_row is not None and source_row.id != server_row.id:
            return WriteResult("conflict", source_row.id)
        if (
            raw.source_message_id
            and server_row.source_message_id
            and server_row.source_message_id != raw.source_message_id
        ):
            return WriteResult("conflict", server_row.id)
        updated = _update_if_changed(server_row, raw)
        _upsert_raw(db, server_row.id, raw)
        _ensure_source(db, server_row.id, account_id, raw)
        return WriteResult("updated" if updated else "existing", server_row.id, updated)

    if source_row is not None:
        if (
            raw.source_message_id
            and source_row.source_message_id
            and source_row.source_message_id != raw.source_message_id
        ):
            return WriteResult("conflict", source_row.id)
        source_server_id = _positive_server_id(
            int(source_row.server_id) if source_row.server_id is not None else None
        )
        if server_id is not None and source_server_id is not None and server_id != source_server_id:
            return WriteResult("conflict", source_row.id)
        if source_server_id is None and server_id is not None:
            source_row.server_id = Decimal(server_id)
            updated = _update_if_changed(source_row, raw)
            _upsert_raw(db, source_row.id, raw)
            _ensure_source(db, source_row.id, account_id, raw)
            return WriteResult("renumbered", source_row.id, updated)
        updated = _update_if_changed(source_row, raw)
        _upsert_raw(db, source_row.id, raw)
        _ensure_source(db, source_row.id, account_id, raw)
        return WriteResult("updated" if updated else "existing", source_row.id, updated)

    message = _new_message(account_id, conversation_id, raw)
    db.add(message)
    db.flush()
    _upsert_raw(db, message.id, raw)
    _ensure_source(db, message.id, account_id, raw)
    return WriteResult("inserted", message.id)


def upsert_messages(
    db: Session, account_id: int, conversation_id: int, batch: list[RawMessage]
) -> list[WriteResult]:
    """Write a batch from one table, using the single-row writer for merges and edits."""
    if not batch:
        return []
    first = batch[0]
    source_db, source_table, generation = first.source_db, first.source_table, first.source_generation
    local_ids = [raw.local_id for raw in batch]
    server_ids = [raw.server_id for raw in batch if _positive_server_id(raw.server_id) is not None]
    source_filters = (
        MessageSource.account_id == account_id,
        MessageSource.source_db == source_db,
        MessageSource.source_table == source_table,
        MessageSource.source_generation == generation,
    )
    aliases = {
        local_id: (message, raw_id)
        for local_id, message, raw_id in db.execute(
            select(MessageSource.local_id, Message, MessageRaw.message_id)
            .join(Message, Message.id == MessageSource.message_id)
            .outerjoin(MessageRaw, MessageRaw.message_id == Message.id)
            .where(*source_filters, MessageSource.local_id.in_(local_ids))
        )
    }
    if len(aliases) == len(batch) and all(
        aliases[raw.local_id][1] is not None
        and aliases[raw.local_id][0].conversation_id == conversation_id
        and _same_content(aliases[raw.local_id][0], raw)
        and (
            not raw.source_message_id
            or aliases[raw.local_id][0].source_message_id == raw.source_message_id
        )
        and (
            _positive_server_id(raw.server_id) is None
            or aliases[raw.local_id][0].server_id == raw.server_id
        )
        for raw in batch
    ):
        return [WriteResult("existing", aliases[raw.local_id][0].id) for raw in batch]

    if (
        not aliases
        and len(server_ids) == len(set(server_ids))
        and generation
        and not any(raw.source_message_id for raw in batch)
    ):
        collision = db.scalar(
            select(Message.id)
            .where(
                Message.account_id == account_id,
                or_(
                    (Message.source_db == source_db)
                    & (Message.source_table == source_table)
                    & (Message.source_generation == generation)
                    & Message.local_id.in_(local_ids),
                    (Message.conversation_id == conversation_id) & Message.server_id.in_(server_ids),
                ),
            )
            .limit(1)
        )
        if collision is None:
            messages = [_new_message(account_id, conversation_id, raw) for raw in batch]
            db.add_all(messages)
            db.flush()
            pairs = list(zip(messages, batch, strict=True))
            db.execute(
                insert(MessageRaw).values([
                    {
                        "message_id": message.id,
                        "content_raw": raw.content_raw,
                        "content_encoding": raw.content_raw_encoding,
                        "source_meta": raw.source_meta,
                        "source_encoding": raw.source_meta_encoding,
                    }
                    for message, raw in pairs
                ]),
            )
            db.execute(
                insert(MessageSource).values([
                    {
                        "message_id": message.id, "account_id": account_id,
                        "source_db": source_db, "source_table": source_table,
                        "source_generation": generation, "local_id": raw.local_id,
                    }
                    for message, raw in pairs
                ]),
            )
            return [WriteResult("inserted", message.id) for message in messages]

    return [upsert_message(db, account_id, conversation_id, raw) for raw in batch]
