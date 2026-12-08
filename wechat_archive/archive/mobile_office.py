"""Mobile Office message collection and table-generation recovery."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from ..collector.reader import RawMessage
from ..db.models import Account, Conversation
from ..mobile_office.reader import MobileOfficeReadError
from ..services.mobile_office_accounts import reader_for_platform as _reader
from .cursors import advance_cursor, freeze_cursor, get_cursor
from .service import CollectionStats
from .writer import SourceConflict, upsert_messages

_SOURCE_DB = "mobile-office/DataBases_msg.db"


def _fingerprint_value(fingerprint) -> str:
    if fingerprint is None:
        return ""
    payload = json.dumps(fingerprint.__dict__, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _raw_message(item, source_table: str, generation: str) -> RawMessage:
    raw_payload = item.content_raw
    content_hash = hashlib.sha256(
        json.dumps(
            [
                item.external_id,
                item.timestamp_ms,
                item.sender_id,
                item.msg_type,
                item.content_text,
                item.content_json,
                item.content_raw_encoding,
                hashlib.sha256(raw_payload.encode("utf-8")).hexdigest(),
            ],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return RawMessage(
        source_db=_SOURCE_DB,
        source_table=source_table,
        source_generation=generation,
        local_id=item.local_id,
        server_id=None,
        local_type=item.base_type,
        create_time=item.timestamp_ms / 1000.0,
        real_sender_id=0,
        sender_username=item.sender_id,
        sender_display_name=item.sender_name,
        is_self=item.is_self,
        msg_type=item.msg_type,
        content_text=item.content_text,
        content_raw=raw_payload,
        content_raw_encoding=item.content_raw_encoding,
        source_meta="",
        source_meta_encoding="text",
        content_json=item.content_json,
        content_hash=content_hash,
        base_type=item.base_type,
        source_message_id=item.external_id,
    )


def _freeze_cursor_for_failure(db: Session, cursor, guard) -> None:
    with db.begin_nested():
        freeze_cursor(db, cursor)
        if guard is not None:
            guard.checkpoint(db)
    db.commit()


def collect_mobile_office_conversation(
    db: Session,
    account: Account,
    conversation: Conversation,
    *,
    batch_size: int = 500,
    max_messages: int | None = None,
    guard=None,
) -> CollectionStats:
    reader = _reader()
    source_table = f"messageGroup_{conversation.username.rsplit(':', 1)[-1]}"
    group_id = source_table.removeprefix("messageGroup_")
    if not group_id.isdigit():
        raise MobileOfficeReadError("Conversation is not a Mobile Office group")
    stats = CollectionStats(conversations=1)
    cursor = get_cursor(db, account.id, _SOURCE_DB, source_table)
    try:
        fingerprint = reader.table_fingerprint(account.source_identity, group_id)
    except MobileOfficeReadError as exc:
        if cursor is not None:
            _freeze_cursor_for_failure(db, cursor, guard)
        stats.errors.append(f"移动办公来源暂不可读，群游标已冻结：{type(exc).__name__}")
        return stats
    if fingerprint is None:
        return stats
    fingerprint_hash = _fingerprint_value(fingerprint)
    generation = cursor.table_generation if cursor else 0
    last_id = cursor.last_local_id if cursor else 0
    reconcile_from = cursor.reconcile_local_id if cursor else None
    reconciling = cursor is None or reconcile_from is not None
    after = reconcile_from if reconcile_from is not None else last_id
    expected_anchor = cursor.last_source_message_id if cursor else None
    if cursor is not None:
        try:
            anchor = reader.table_anchor(account.source_identity, group_id, after) if after else None
        except MobileOfficeReadError as exc:
            _freeze_cursor_for_failure(db, cursor, guard)
            stats.errors.append(f"移动办公锚点读取失败，群游标已冻结：{type(exc).__name__}")
            return stats
        anchor_mismatch = bool(
            after and (anchor is None or anchor[1] != cursor.last_source_message_id)
        )
        fingerprint_changed = bool(cursor.table_fingerprint and cursor.table_fingerprint != fingerprint_hash)
        if anchor_mismatch or fingerprint_changed:
            generation += 1
            reconciling = True
            after = 0

    upper_local_id = None
    while True:
        limit = min(batch_size, 500)
        if max_messages is not None:
            remaining = max_messages - stats.seen
            if remaining <= 0:
                stats.errors.append("达到本次消息数量上限，移动办公群尚未扫描完成")
                break
            limit = min(limit, remaining)
        try:
            page = reader.read_messages(
                account.source_identity, group_id, after, limit, upper_local_id=upper_local_id,
            )
        except MobileOfficeReadError as exc:
            if cursor is not None:
                _freeze_cursor_for_failure(db, cursor, guard)
            stats.errors.append(f"移动办公消息页读取失败，群游标已冻结：{type(exc).__name__}")
            return stats
        if page.table_fingerprint is None:
            if cursor is not None:
                _freeze_cursor_for_failure(db, cursor, guard)
            stats.errors.append("读取期间移动办公消息表消失，等待重新读取")
            return stats
        if (
            _fingerprint_value(page.table_fingerprint) != fingerprint_hash
            or (after and page.prior_external_id != expected_anchor)
        ):
            if cursor is not None:
                _freeze_cursor_for_failure(db, cursor, guard)
            stats.errors.append("读取期间消息表结构发生变化，已冻结群游标")
            return stats
        upper_local_id = page.upper_local_id
        raw_batch = [_raw_message(item, source_table, f"mobile-office:{generation}") for item in page.items]
        try:
            with db.begin_nested():
                results = upsert_messages(db, account.id, conversation.id, raw_batch)
                if any(result.status == "conflict" for result in results):
                    raise SourceConflict(f"external message identity conflict in {source_table}")
                cursor = advance_cursor(
                    db,
                    account_id=account.id,
                    conversation_id=conversation.id,
                    source_db=_SOURCE_DB,
                    source_table=source_table,
                    last_local_id=last_id if reconciling and page.has_more else page.next_after_local_id,
                    last_create_time=(
                        page.items[-1].timestamp_ms / 1000.0
                        if page.items and not (reconciling and page.has_more) else None
                    ),
                    source_generation=f"mobile-office:{generation}",
                    table_generation=generation,
                    table_fingerprint=fingerprint_hash,
                    status="reconciling" if reconciling and page.has_more else "idle",
                    old_range_count=None,
                    full_reconcile_completed=reconciling and not page.has_more,
                    reconcile_local_id=page.next_after_local_id if reconciling and page.has_more else None,
                    last_source_message_id=page.anchor_external_id if page.items else None,
                )
                db.flush()
                if guard is not None:
                    guard.checkpoint(db, len(results), sum(result.status == "inserted" for result in results))
        except SourceConflict:
            if cursor is not None:
                _freeze_cursor_for_failure(db, cursor, guard)
            stats.errors.append(f"消息身份冲突，已冻结群游标：{source_table}")
            break

        stats.seen += len(results)
        stats.inserted += sum(result.status == "inserted" for result in results)
        stats.updated += sum(result.status == "updated" for result in results)
        db.commit()
        if not page.has_more:
            break
        after = page.next_after_local_id
        expected_anchor = page.anchor_external_id
    return stats
